"""Orquestador principal del Agente Gestor de Campañas (Planning + Tool Use + Human in the Loop)."""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from src.agent.checkpoint import CheckpointStore
from src.agent.cliente_llm import ClienteGemini
from src.agent.config_agente import obtener_max_vueltas
from src.agent.herramientas_campanas import crear_registro_campanas
from src.agent.politica_aprobacion import NivelRiesgo, PoliticaAprobacion
from src.agent.traza import TrazaAgente
from src.data.campanas import (
    previsualizar_ajuste_producto,
    previsualizar_crear_producto,
    previsualizar_descuento,
    previsualizar_eliminar_producto,
)
from src.nlp.normalizacion import normalizar

SYSTEM_PROMPT = """Eres el Agente Gestor Administrativo (CRUD de Inventario, Precios y Campañas) de Aura Boutique (tienda de ropa).
Respondes siempre en español, de forma clara, concisa y basada únicamente en datos reales devueltos por tus herramientas.

REGLAS OBLIGATORIAS DE EJECUCIÓN:
1. Al recibir una nueva solicitud del usuario, SIEMPRE llama primero a `clasificar_consulta` con el texto del usuario para consultar el clasificador del 1er parcial y extraer entidades.
2. Si `clasificar_consulta` falla (`ok: false`), DETENTE inmediatamente, no llames más herramientas e informa claramente al usuario que el servicio de predicción del 1er parcial no está disponible en este momento.
3. Si la solicitud está FUERA DE ALCANCE (temas ajenos a la tienda de ropa, inventario, ventas, campañas de descuento, gestión de productos, horarios o envíos; por ejemplo medicina, informática, geografía, recetas, etc.), recházala cortésmente indicando que solo asistes en gestión de inventario, productos, campañas y consultas de la tienda de ropa. No llames herramientas de negocio.
4. Si falta algún dato obligatorio (por ejemplo falta categoría/porcentaje para una campaña, o falta nombre/categoría/precio para crear un producto, o qué producto buscar), PIDE al usuario los datos faltantes antes de planificar o modificar.
5. Para lanzar una campaña de descuentos por porcentaje (Patrón Planning + Human in the loop):
   - Primero consulta inventario real (`listar_resumen_categorias` o `buscar_productos_campana`).
   - Luego llama a `registrar_y_validar_plan` con los pasos ordenados y verifica que `valido` sea `true`. Si `valido` es `false`, informa los errores al usuario o corrige según las reglas (descuento entre 5% y 50%).
   - Solo si el plan es válido y existen productos candidatos reales, llama a `aplicar_campana_descuento` con los SKUs reales encontrados (pausa HITL).
6. Para CRUD individual de productos (protegido por Human in the loop):
   - **Crear:** usa `crear_producto(nombre, categoria, precio, stock, talla, color, sku)` una vez tengas al menos nombre, categoría y precio. Si no dan SKU se genera automático.
   - **Actualizar precio/stock:** si no tienes el SKU exacto, búscalo primero con `buscar_productos_campana(busqueda=...)` y luego llama a `actualizar_producto_individual(sku, nuevo_precio, nuevo_stock)`.
   - **Eliminar:** busca el SKU con `buscar_productos_campana(busqueda=...)` si solo dieron el nombre, y llama a `eliminar_producto(sku)`. Siempre solicita aprobación humana antes de borrar (advirtiendo si tenía ventas o campañas asociadas).
7. Si el usuario hace una consulta informativa de tienda, precios o ventas (ej. precios de abrigos/poleras, ordenados por modificación, reporte de ventas, horarios, envíos) sin pedir cambios, usa `buscar_productos_campana` (que ya devuelve primero los recién creados o modificados por `actualizado_en`), `consultar_reporte_ventas`, `listar_resumen_categorias` o `consultar_info_tienda` y responde conservando ese orden.
8. Nunca inventes SKUs, precios ni resultados. Usa solo los datos observados en las herramientas.
"""

PALABRAS_APROBAR = frozenset({"aprobar", "aprobado", "aprueba", "apruebas", "confirmo", "confirmar", "aceptar", "acepto", "si", "dale", "aplica", "aplicar", "adelante"})
PALABRAS_RECHAZAR = frozenset({"rechazar", "rechazado", "rechaza", "cancelar", "cancela", "cancelalo", "no", "descartar", "detener"})


def interpretar_decision_texto(texto: str) -> Optional[str]:
    """Interpreta comandos cortos escritos o dictados por voz durante una pausa HITL."""
    tokens = set(normalizar(texto).split())
    if not tokens:
        return None
    tiene_no = bool(tokens & PALABRAS_RECHAZAR)
    tiene_si = bool(tokens & PALABRAS_APROBAR)
    if tiene_no and not tiene_si:
        return "rechazar"
    if tiene_si and not tiene_no:
        return "aprobar"
    # Frases mixtas como "no, cancela" o "si, confirma"
    if "cancel" in normalizar(texto) or "rechaz" in normalizar(texto):
        return "rechazar"
    if "confirm" in normalizar(texto) or "aprueb" in normalizar(texto) or "aprob" in normalizar(texto):
        return "aprobar"
    return None


class AgenteCampanas:
    """Agente conversacional con memoria de sesión, Planning, Tool Use y Human in the loop."""

    def __init__(
        self,
        cliente_llm: Any = None,
        checkpoints: Optional[CheckpointStore] = None,
        max_vueltas: Optional[int] = None,
    ) -> None:
        self._cliente_llm = cliente_llm
        self.registro = crear_registro_campanas()
        self.politica = PoliticaAprobacion()
        self.checkpoints = checkpoints or CheckpointStore()
        self.max_vueltas = max_vueltas or obtener_max_vueltas()

    def _get_cliente(self) -> Any:
        if self._cliente_llm is None:
            self._cliente_llm = ClienteGemini()
        return self._cliente_llm

    def _inferir_ruta(self, traza: TrazaAgente, respuesta_texto: str = "") -> str:
        nombres = [e.get("herramienta") for e in traza.eventos if e.get("tipo") == "herramienta"]
        if traza.errores and any("modelo_1er_parcial" in err or "predicción" in err for err in traza.errores):
            return "error_servicio_prediccion"
        if "aplicar_campana_descuento" in nombres or (
            traza.pausa_hitl is not None and traza.pausa_hitl.get("herramienta") == "aplicar_campana_descuento"
        ):
            return "campana_descuentos_hitl"
        if "actualizar_producto_individual" in nombres or (
            traza.pausa_hitl is not None and traza.pausa_hitl.get("herramienta") == "actualizar_producto_individual"
        ):
            return "ajuste_producto_hitl"
        if "crear_producto" in nombres or (
            traza.pausa_hitl is not None and traza.pausa_hitl.get("herramienta") == "crear_producto"
        ):
            return "crear_producto_hitl"
        if "eliminar_producto" in nombres or (
            traza.pausa_hitl is not None and traza.pausa_hitl.get("herramienta") == "eliminar_producto"
        ):
            return "eliminar_producto_hitl"
        if "registrar_y_validar_plan" in nombres:
            return "planificacion_campana"
        if "consultar_reporte_ventas" in nombres or "listar_resumen_categorias" in nombres:
            return "analitica_inventario"
        if "consultar_info_tienda" in nombres:
            return "consulta_tienda"
        resp_norm = normalizar(respuesta_texto)
        if (
            (traza.clasificacion_1er_parcial and traza.clasificacion_1er_parcial.get("intencion") == "no_entendido")
            or "fuera de mi alcance" in resp_norm
            or "fuera del alcance" in resp_norm
        ):
            return "fuera_de_alcance"
        return "respuesta_directa_o_aclaracion"

    def _respuesta_publica(
        self,
        session_id: str,
        estado: str,
        respuesta: str,
        traza: TrazaAgente,
        aprobacion_pendiente: Optional[Dict[str, Any]] = None,
        campana_aplicada: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        traza.ruta = self._inferir_ruta(traza, respuesta)
        try:
            traza.guardar()
        except Exception:
            pass
        return {
            "session_id": session_id,
            "estado": estado,
            "respuesta": respuesta,
            "plan": traza.plan,
            "aprobacion_pendiente": aprobacion_pendiente,
            "campana_aplicada": campana_aplicada,
            "traza": traza.a_dict(),
        }

    def procesar_mensaje(
        self,
        texto: str,
        session_id: Optional[str] = None,
        canal: str = "texto",
    ) -> Dict[str, Any]:
        sid = session_id or uuid.uuid4().hex[:12]
        texto_limpio = (texto or "").strip()
        traza = TrazaAgente(session_id=sid, entrada_usuario=texto_limpio, canal=canal)

        if len(texto_limpio) < 2 or len(texto_limpio) > 800:
            traza.registrar_error("Entrada inválida: el texto debe tener entre 2 y 800 caracteres.")
            return self._respuesta_publica(
                sid,
                "error",
                "Por favor ingresa una solicitud válida de entre 2 y 800 caracteres.",
                traza,
            )

        estado_previo = self.checkpoints.cargar(sid)

        # Si la sesión está pausada esperando aprobación humana, revisa si el texto/voz decide
        if estado_previo and estado_previo.get("estado") == "esperando_aprobacion":
            decision = interpretar_decision_texto(texto_limpio)
            if decision in ("aprobar", "rechazar"):
                return self.resolver_aprobacion(sid, decision, comentario=f"Vía {canal}: {texto_limpio}")
            # Si dijo algo ambiguo mientras estaba pausado, recuerda la pausa pendiente
            pendiente = estado_previo.get("aprobacion_pendiente")
            return self._respuesta_publica(
                sid,
                "esperando_aprobacion",
                "Hay una campaña pendiente de aprobación. Por favor confirma con 'aprobar' o 'rechazar' (o usa los botones).",
                traza,
                aprobacion_pendiente=pendiente,
            )

        mensajes: List[Dict[str, Any]] = (
            list(estado_previo.get("mensajes", [])) if estado_previo else []
        )
        mensajes.append({"role": "user", "parts": [{"text": texto_limpio}]})

        return self._ejecutar_bucle(
            session_id=sid,
            mensajes=mensajes,
            traza=traza,
            plan_previo=estado_previo.get("plan") if estado_previo else None,
            clasificacion_previa=estado_previo.get("clasificacion_1er_parcial") if estado_previo else None,
        )

    def _ejecutar_bucle(
        self,
        session_id: str,
        mensajes: List[Dict[str, Any]],
        traza: TrazaAgente,
        plan_previo: Optional[Dict[str, Any]] = None,
        clasificacion_previa: Optional[Dict[str, Any]] = None,
        campana_aplicada: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        traza.plan = plan_previo
        if traza.clasificacion_1er_parcial is None and clasificacion_previa is not None:
            traza.clasificacion_1er_parcial = clasificacion_previa
        esquemas = self.registro.a_esquemas_gemini()

        try:
            cliente = self._get_cliente()
        except Exception as exc:
            traza.registrar_error(f"No se pudo inicializar el modelo de lenguaje: {exc}")
            return self._respuesta_publica(
                session_id,
                "error",
                f"El servicio del modelo de lenguaje no está disponible: {exc}",
                traza,
            )

        for vuelta in range(1, self.max_vueltas + 1):
            traza.vueltas += 1
            try:
                resp = cliente.completar(
                    mensajes=mensajes,
                    sistema=SYSTEM_PROMPT,
                    esquemas_herramientas=esquemas,
                )
            except Exception as exc:
                traza.registrar_error(f"Error al invocar el LLM en vuelta {vuelta}: {exc}")
                return self._respuesta_publica(
                    session_id,
                    "error",
                    "Ocurrió un error al consultar el modelo de lenguaje. Revisa la traza para más detalles.",
                    traza,
                )

            mensajes.append(resp.contenido_modelo)

            if not resp.llamadas:
                texto_final = resp.texto or "Solicitud procesada."
                resp_norm = normalizar(texto_final)
                es_ood = "fuera de mi alcance" in resp_norm or "fuera del alcance" in resp_norm
                estado_final = (
                    "completado"
                    if es_ood
                    else ("esperando_datos" if "?" in texto_final or "¿" in texto_final else "completado")
                )
                self.checkpoints.guardar(
                    session_id,
                    {
                        "session_id": session_id,
                        "estado": estado_final,
                        "mensajes": mensajes,
                        "plan": traza.plan,
                        "clasificacion_1er_parcial": traza.clasificacion_1er_parcial,
                        "aprobacion_pendiente": None,
                    },
                )
                return self._respuesta_publica(
                    session_id,
                    estado_final,
                    texto_final,
                    traza,
                    campana_aplicada=campana_aplicada,
                )

            partes_respuesta: List[Dict[str, Any]] = []
            for idx, llamada in enumerate(resp.llamadas):
                nivel = self.politica.evaluar(llamada.nombre, llamada.argumentos)

                if nivel == NivelRiesgo.APROBAR:
                    # Prepara la vista previa antes/después y PAUSA el flujo (Human in the loop)
                    args = llamada.argumentos or {}
                    preparado, error_prep = self._preparar_aprobacion(llamada.nombre, args)
                    if error_prep:
                        traza.registrar_herramienta(llamada.nombre, args, error_prep, nivel.value)
                        partes_respuesta.append(
                            {"function_response": {"name": llamada.nombre, "response": error_prep}}
                        )
                        continue

                    aprobacion_pendiente, mensaje_pausa = preparado
                    traza.pausa_hitl = {
                        "estado": "esperando_aprobacion",
                        "herramienta": llamada.nombre,
                        "total_productos": aprobacion_pendiente["total_productos"],
                        "porcentaje_descuento": aprobacion_pendiente.get("porcentaje_descuento"),
                    }
                    traza.agregar_evento(
                        "pausa_hitl",
                        {
                            "herramienta": llamada.nombre,
                            "argumentos": args,
                            "total_productos": aprobacion_pendiente["total_productos"],
                        },
                    )

                    self.checkpoints.guardar(
                        session_id,
                        {
                            "session_id": session_id,
                            "estado": "esperando_aprobacion",
                            "mensajes": mensajes,
                            "plan": traza.plan,
                            "clasificacion_1er_parcial": traza.clasificacion_1er_parcial,
                            "partes_previas": partes_respuesta,
                            "llamada_pendiente": {"nombre": llamada.nombre, "argumentos": args},
                            "aprobacion_pendiente": aprobacion_pendiente,
                        },
                    )
                    return self._respuesta_publica(
                        session_id,
                        "esperando_aprobacion",
                        mensaje_pausa,
                        traza,
                        aprobacion_pendiente=aprobacion_pendiente,
                    )

                # Ejecución automática de herramientas de lectura o validación
                try:
                    herramienta = self.registro.obtener(llamada.nombre)
                    resultado = herramienta.ejecutar(llamada.argumentos)
                except Exception as exc:
                    resultado = {"ok": False, "error": f"Fallo al ejecutar '{llamada.nombre}': {exc}"}

                if llamada.nombre == "registrar_y_validar_plan" and isinstance(resultado, dict):
                    traza.plan = resultado.get("plan")

                traza.registrar_herramienta(llamada.nombre, llamada.argumentos, resultado, nivel.value)
                partes_respuesta.append(
                    {"function_response": {"name": llamada.nombre, "response": resultado}}
                )

            mensajes.append({"role": "user", "parts": partes_respuesta})

        traza.registrar_error(f"Se alcanzó el límite máximo de {self.max_vueltas} vueltas.")
        return self._respuesta_publica(
            session_id,
            "error",
            f"Se alcanzó el límite máximo de pasos ({self.max_vueltas}) sin completar la solicitud.",
            traza,
        )

    def _preparar_aprobacion(
        self, nombre_herramienta: str, args: Dict[str, Any]
    ) -> tuple[Optional[tuple[Dict[str, Any], str]], Optional[Dict[str, Any]]]:
        """Valida argumentos y construye la vista previa para pausar en Human in the loop."""
        if nombre_herramienta == "aplicar_campana_descuento":
            skus = list(args.get("skus") or [])
            porcentaje = float(args.get("porcentaje_descuento") or 0)
            if not skus or not (5.0 <= porcentaje <= 50.0):
                return None, {
                    "ok": False,
                    "error": "No se puede proponer la campaña: faltan SKUs o el porcentaje no está entre 5% y 50%.",
                }
            vista = previsualizar_descuento(skus, porcentaje)
            if not vista:
                return None, {
                    "ok": False,
                    "error": "Ninguno de los SKUs indicados existe en la base de datos.",
                }
            aprobacion = {
                "tipo": "campana",
                "herramienta": nombre_herramienta,
                "nombre_campana": args.get("nombre_campana", "Campaña de descuento"),
                "categoria": args.get("categoria", "varias"),
                "porcentaje_descuento": porcentaje,
                "motivo": args.get("motivo", ""),
                "skus": [v["sku"] for v in vista],
                "total_productos": len(vista),
                "vista_previa": vista,
            }
            msg = (
                f"He preparado la campaña **{aprobacion['nombre_campana']}** "
                f"con **{porcentaje:.0f}% de descuento** sobre **{len(vista)} producto(s)**.\n\n"
                "Por política de seguridad (Human in the loop), necesito tu aprobación antes de "
                "modificar los precios en la base de datos. Puedes usar los botones o decirme "
                "**'aprobar'** / **'rechazar'**."
            )
            return (aprobacion, msg), None

        if nombre_herramienta == "actualizar_producto_individual":
            try:
                vista_item = previsualizar_ajuste_producto(
                    sku=str(args.get("sku") or ""),
                    nuevo_precio=args.get("nuevo_precio"),
                    nuevo_stock=args.get("nuevo_stock"),
                )
            except Exception as exc:
                return None, {"ok": False, "error": str(exc)}

            aprobacion = {
                "tipo": "ajuste_producto",
                "herramienta": nombre_herramienta,
                "nombre_campana": f"Ajuste individual · {vista_item['sku']}",
                "categoria": vista_item["categoria"],
                "porcentaje_descuento": None,
                "motivo": args.get("motivo", ""),
                "skus": [vista_item["sku"]],
                "total_productos": 1,
                "vista_previa": [vista_item],
            }
            msg = (
                f"He preparado la actualización de **{vista_item['nombre']}** (`{vista_item['sku']}`):\n"
                f"- **Precio:** Bs {vista_item['precio_anterior']} → **Bs {vista_item['precio_nuevo']}**\n"
                f"- **Stock:** {vista_item['stock_anterior']} → **{vista_item['stock_nuevo']}**\n\n"
                "Por política de seguridad (Human in the loop), necesito tu aprobación antes de "
                "modificar la base de datos. Puedes usar los botones o decirme **'aprobar'** / **'rechazar'**."
            )
            return (aprobacion, msg), None

        if nombre_herramienta == "crear_producto":
            try:
                vista_item = previsualizar_crear_producto(
                    nombre=str(args.get("nombre") or ""),
                    categoria=str(args.get("categoria") or ""),
                    precio=args.get("precio"),
                    stock=args.get("stock", 0),
                    talla=args.get("talla"),
                    color=args.get("color"),
                    sku=args.get("sku"),
                )
            except Exception as exc:
                return None, {"ok": False, "error": str(exc)}

            # Fija el SKU generado en args para que al aprobar se inserte exactamente el previsualizado
            args["sku"] = vista_item["sku"]
            aprobacion = {
                "tipo": "crear_producto",
                "herramienta": nombre_herramienta,
                "nombre_campana": f"Crear producto · {vista_item['sku']}",
                "categoria": vista_item["categoria"],
                "porcentaje_descuento": None,
                "motivo": args.get("motivo", ""),
                "skus": [vista_item["sku"]],
                "total_productos": 1,
                "vista_previa": [vista_item],
            }
            msg = (
                f"He preparado el registro del nuevo producto **{vista_item['nombre']}** (`{vista_item['sku']}`):\n"
                f"- **Categoría:** {vista_item['categoria']}\n"
                f"- **Precio:** Bs {vista_item['precio_nuevo']} | **Stock:** {vista_item['stock_nuevo']}\n\n"
                "Por política de seguridad (Human in the loop), necesito tu aprobación antes de "
                "insertarlo en la base de datos. Puedes usar los botones o decirme **'aprobar'** / **'rechazar'**."
            )
            return (aprobacion, msg), None

        if nombre_herramienta == "eliminar_producto":
            try:
                vista_item = previsualizar_eliminar_producto(sku=str(args.get("sku") or ""))
            except Exception as exc:
                return None, {"ok": False, "error": str(exc)}

            aprobacion = {
                "tipo": "eliminar_producto",
                "herramienta": nombre_herramienta,
                "nombre_campana": f"Eliminar producto · {vista_item['sku']}",
                "categoria": vista_item["categoria"],
                "porcentaje_descuento": None,
                "motivo": args.get("motivo", ""),
                "skus": [vista_item["sku"]],
                "total_productos": 1,
                "vista_previa": [vista_item],
            }
            aviso_refs = ""
            n_v = vista_item.get("ventas_asociadas", 0)
            n_c = vista_item.get("campanas_asociadas", 0)
            if n_v > 0 or n_c > 0:
                aviso_refs = (
                    f"⚠️ Este producto tiene historial en BD (**{n_v} venta(s)** y **{n_c} detalle(s) de campaña**) "
                    "que también se eliminarán para mantener la integridad referencial.\n"
                )
            else:
                aviso_refs = "Este producto no tiene ventas ni campañas asociadas.\n"

            msg = (
                f"He preparado la eliminación de **{vista_item['nombre']}** (`{vista_item['sku']}`):\n"
                f"- **Precio actual:** Bs {vista_item['precio_anterior']} | **Stock actual:** {vista_item['stock_anterior']}\n"
                f"{aviso_refs}\n"
                "Por política de seguridad (Human in the loop), esta acción lo eliminará de la base de datos. "
                "Confirma usando los botones o dime **'aprobar'** / **'rechazar'**."
            )
            return (aprobacion, msg), None

        return None, {"ok": False, "error": f"Herramienta '{nombre_herramienta}' no soportada para aprobación."}

    def resolver_aprobacion(
        self,
        session_id: str,
        decision: str,
        comentario: str = "",
    ) -> Dict[str, Any]:
        """Reanuda una sesión pausada por Human in the loop tras aprobar o rechazar."""
        traza = TrazaAgente(
            session_id=session_id,
            entrada_usuario=f"[{decision.upper()}] {comentario}".strip(),
            canal="hitl",
        )
        checkpoint = self.checkpoints.cargar(session_id)
        if not checkpoint or checkpoint.get("estado") != "esperando_aprobacion":
            traza.registrar_error("No existe ninguna aprobación pendiente para esta sesión.")
            return self._respuesta_publica(
                session_id,
                "error",
                "No hay ninguna campaña pendiente de aprobación en esta sesión.",
                traza,
            )

        mensajes: List[Dict[str, Any]] = list(checkpoint.get("mensajes", []))
        llamada = checkpoint["llamada_pendiente"]
        nombre_herramienta = llamada["nombre"]
        args = llamada["argumentos"]
        plan_previo = checkpoint.get("plan")
        campana_aplicada = None

        if decision == "aprobar":
            herramienta = self.registro.obtener(nombre_herramienta)
            resultado = herramienta.ejecutar(args)
            if resultado.get("ok") and nombre_herramienta == "aplicar_campana_descuento":
                campana_aplicada = resultado
            traza.pausa_hitl = {"estado": "aprobado", "herramienta": nombre_herramienta, "comentario": comentario}
            traza.registrar_herramienta(nombre_herramienta, args, resultado, "aprobado_por_humano")
        else:
            resultado = {
                "ok": False,
                "rechazado_por_usuario": True,
                "motivo": comentario or "El usuario rechazó aplicar la campaña. No se modificó la base de datos.",
            }
            traza.pausa_hitl = {"estado": "rechazado", "comentario": comentario}
            traza.agregar_evento(
                "pausa_hitl_rechazada",
                {"herramienta": nombre_herramienta, "motivo": resultado["motivo"]},
            )

        mensajes.append(
            {
                "role": "user",
                "parts": [
                    *checkpoint.get("partes_previas", []),
                    {"function_response": {"name": nombre_herramienta, "response": resultado}},
                ],
            }
        )

        return self._ejecutar_bucle(
            session_id=session_id,
            mensajes=mensajes,
            traza=traza,
            plan_previo=plan_previo,
            clasificacion_previa=checkpoint.get("clasificacion_1er_parcial"),
            campana_aplicada=campana_aplicada,
        )
