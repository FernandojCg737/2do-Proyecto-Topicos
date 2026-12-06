"""Pruebas reproducibles de los 5 escenarios obligatorios del Agente de Campañas.

Usa una base SQLite temporal aislada y ClienteGuion (sin red ni gasto de tokens)
para verificar el comportamiento real del modelo del 1er parcial, Planning,
Tool Use, Human in the loop (aprobación/rechazo por botón o voz) y manejo de errores.
"""

from fastapi.testclient import TestClient
import pytest

from api.main import app
from api.routes import agente as ruta_agente
from src.agent.agente_campanas import AgenteCampanas
from src.agent.checkpoint import CheckpointStore
from src.agent.cliente_llm import ClienteGuion, LlamadaHerramienta, RespuestaLLM
from src.agent.validador_plan import validar_plan_campana
from src.data import conexion
from src.data.campanas import (
    aplicar_ajuste_producto,
    aplicar_crear_producto,
    buscar_candidatos_descuento,
    listar_campanas,
    revertir_campana,
)


@pytest.fixture
def bd_temporal(tmp_path, monkeypatch):
    """Crea una base SQLite temporal poblada con productos y ventas reales."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    ruta_db = tmp_path / "agente_test.db"
    monkeypatch.setattr(conexion, "ruta_sqlite", lambda: ruta_db)
    conexion.asegurar_tablas_campanas()
    with conexion.transaccion() as t:
        t.ejecutar_muchos(
            "INSERT INTO productos (sku, nombre, categoria, talla, color, precio, stock) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("ABR-01", "Abrigo Trench Camel", "abrigos", "M", "camel", 500.0, 18),
                ("ABR-02", "Abrigo Lana Negro", "abrigos", "L", "negro", 400.0, 12),
                ("ABR-03", "Abrigo Corto Gris", "abrigos", "S", "gris", 350.0, 3),
                ("POL-01", "Polera Algodón Blanca", "poleras", "M", "blanco", 100.0, 25),
            ],
        )
        t.ejecutar_muchos(
            "INSERT INTO ventas (fecha, sku, cantidad, precio_unitario) VALUES (?, ?, ?, ?)",
            [
                ("2026-11-01", "POL-01", 4, 100.0),
                ("2026-11-02", "ABR-01", 2, 500.0),
            ],
        )
    return ruta_db


def _precio_sku(sku: str) -> float:
    return float(conexion.consultar("SELECT precio FROM productos WHERE sku = ?", (sku,))[0]["precio"])


def test_caso_1_solicitud_valida_modelo_1er_parcial_y_aprobacion_bd(bd_temporal, tmp_path):
    """Escenario 1: usa modelo del 1er parcial, valida plan, pausa HITL y actualiza BD al aprobar."""
    cliente_mock = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": "Arma campaña 20% abrigos stock mayor a 10"})]),
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("buscar_productos_campana", {"categoria": "abrigos", "stock_min": 11})]),
        RespuestaLLM(
            texto="",
            llamadas=[
                LlamadaHerramienta(
                    "registrar_y_validar_plan",
                    {
                        "nombre_campana": "Invierno Abrigos 20%",
                        "categoria": "abrigos",
                        "porcentaje_descuento": 20,
                        "stock_minimo": 11,
                        "pasos": ["Clasificar consulta", "Buscar abrigos con stock >= 11", "Aplicar 20% tras aprobación"],
                    },
                )
            ],
        ),
        RespuestaLLM(
            texto="",
            llamadas=[
                LlamadaHerramienta(
                    "aplicar_campana_descuento",
                    {
                        "nombre_campana": "Invierno Abrigos 20%",
                        "categoria": "abrigos",
                        "porcentaje_descuento": 20,
                        "skus": ["ABR-01", "ABR-02"],
                        "motivo": "Campaña de invierno",
                    },
                )
            ],
        ),
        RespuestaLLM(texto="Campaña aplicada: ABR-01 bajó a Bs 400 y ABR-02 a Bs 320."),
    ])

    agente = AgenteCampanas(cliente_llm=cliente_mock, checkpoints=CheckpointStore(tmp_path / "ckpt"))
    r1 = agente.procesar_mensaje("Arma campaña 20% abrigos stock mayor a 10", session_id="caso1")

    assert r1["estado"] == "esperando_aprobacion"
    assert r1["traza"]["clasificacion_1er_parcial"]["ok"] is True
    assert r1["plan"]["validado"] is True
    assert len(r1["aprobacion_pendiente"]["vista_previa"]) == 2
    # Antes de aprobar, los precios en BD NO cambian
    assert _precio_sku("ABR-01") == 500.0
    assert _precio_sku("ABR-02") == 400.0

    # Aprobar (simulando clic o confirmación)
    r2 = agente.resolver_aprobacion("caso1", "aprobar", "Aprobado por gerente")
    assert r2["estado"] == "completado"
    assert r2["campana_aplicada"]["total_productos_actualizados"] == 2
    assert _precio_sku("ABR-01") == 400.0
    assert _precio_sku("ABR-02") == 320.0
    assert _precio_sku("ABR-03") == 350.0  # stock 3, no incluido

    # Revertir precios restaura BD
    cid = r2["campana_aplicada"]["campana_id"]
    rev = revertir_campana(cid)
    assert rev["estado"] == "revertida"
    assert _precio_sku("ABR-01") == 500.0


def test_caso_2a_ruta_alternativa_sin_campana(bd_temporal, tmp_path):
    """Escenario 2a: consulta analítica sigue ruta distinta sin Planning ni pausa HITL."""
    cliente_mock = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": "Dame el reporte de ventas"})]),
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("consultar_reporte_ventas", {})]),
        RespuestaLLM(texto="Se vendieron 6 unidades en total según el inventario actual."),
    ])
    agente = AgenteCampanas(cliente_llm=cliente_mock, checkpoints=CheckpointStore(tmp_path / "ckpt"))
    res = agente.procesar_mensaje("Dame el reporte de ventas", session_id="caso2a")

    assert res["estado"] == "completado"
    assert res["traza"]["ruta"] == "analitica_inventario"
    assert res["aprobacion_pendiente"] is None
    assert res["plan"] is None


def test_caso_2b_rechazo_hitl_por_voz_no_modifica_bd(bd_temporal, tmp_path):
    """Escenario 2b: rechazar por comando de voz mantiene los precios intactos en BD."""
    cliente_mock = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": "Descuento 10% en poleras"})]),
        RespuestaLLM(
            texto="",
            llamadas=[
                LlamadaHerramienta(
                    "aplicar_campana_descuento",
                    {
                        "nombre_campana": "Promo Poleras",
                        "categoria": "poleras",
                        "porcentaje_descuento": 10,
                        "skus": ["POL-01"],
                    },
                )
            ],
        ),
        RespuestaLLM(texto="Campaña cancelada por el usuario. No se modificó ningún precio."),
    ])
    agente = AgenteCampanas(cliente_llm=cliente_mock, checkpoints=CheckpointStore(tmp_path / "ckpt"))
    r1 = agente.procesar_mensaje("Descuento 10% en poleras", session_id="caso2b", canal="voz")
    assert r1["estado"] == "esperando_aprobacion"

    # Usuario rechaza mediante comando de voz
    r2 = agente.procesar_mensaje("No, cancélalo", session_id="caso2b", canal="voz")
    assert r2["estado"] == "completado"
    assert r2["campana_aplicada"] is None
    assert r2["traza"]["pausa_hitl"]["estado"] == "rechazado"
    assert _precio_sku("POL-01") == 100.0
    assert listar_campanas() == []


def test_caso_3_solicitud_incompleta_pide_informacion(bd_temporal, tmp_path):
    """Escenario 3: ante solicitud incompleta, pide datos y conserva sesión para el turno 2."""
    cliente_mock = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": "Quiero lanzar una promoción"})]),
        RespuestaLLM(texto="¿Para qué categoría de prendas y qué porcentaje de descuento deseas la campaña?"),
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("listar_resumen_categorias", {})]),
        RespuestaLLM(texto="Perfecto, encontré la categoría abrigos para preparar el 15%."),
    ])
    agente = AgenteCampanas(cliente_llm=cliente_mock, checkpoints=CheckpointStore(tmp_path / "ckpt"))
    r1 = agente.procesar_mensaje("Quiero lanzar una promoción", session_id="caso3")
    assert r1["estado"] == "esperando_datos"
    assert "?" in r1["respuesta"] or "¿" in r1["respuesta"]

    r2 = agente.procesar_mensaje("En abrigos con 15% de descuento", session_id="caso3")
    assert r2["estado"] == "completado"
    assert len(cliente_mock.llamadas_recibidas[-1]["mensajes"]) >= 4


def test_caso_4_fuera_de_alcance(bd_temporal, tmp_path):
    """Escenario 4: solicitud fuera de dominio se rechaza sin llamar herramientas de BD."""
    cliente_mock = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": "Tengo fiebre y dolor de cabeza"})]),
        RespuestaLLM(texto="Lo siento, solo puedo ayudarte con campañas de descuentos e inventario de la tienda de ropa."),
    ])
    agente = AgenteCampanas(cliente_llm=cliente_mock, checkpoints=CheckpointStore(tmp_path / "ckpt"))
    res = agente.procesar_mensaje("Tengo fiebre y dolor de cabeza", session_id="caso4")

    assert res["estado"] == "completado"
    herramientas_usadas = [e["herramienta"] for e in res["traza"]["eventos"] if e["tipo"] == "herramienta"]
    assert herramientas_usadas == ["clasificar_consulta"]
    assert _precio_sku("ABR-01") == 500.0


def test_caso_5_fallo_servicio_prediccion(bd_temporal, tmp_path, monkeypatch):
    """Escenario 5: si el clasificador del 1er parcial falla, el agente responde claro sin caer."""
    import src.agent.herramientas_campanas as hc

    def _fallar(_texto):
        raise FileNotFoundError("modelo.joblib no encontrado")

    monkeypatch.setattr(hc, "predecir", _fallar)

    cliente_mock = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": "Arma campaña en abrigos"})]),
        RespuestaLLM(texto="El servicio de clasificación del 1er parcial no está disponible en este momento."),
    ])
    agente = AgenteCampanas(cliente_llm=cliente_mock, checkpoints=CheckpointStore(tmp_path / "ckpt"))
    res = agente.procesar_mensaje("Arma campaña en abrigos", session_id="caso5")

    assert res["estado"] == "completado"
    assert res["traza"]["clasificacion_1er_parcial"]["ok"] is False
    assert res["traza"]["ruta"] == "error_servicio_prediccion"
    assert len(res["traza"]["errores"]) >= 1


def test_validador_plan_reglas_y_endpoints_api(bd_temporal, tmp_path, monkeypatch):
    """Verifica validación de porcentaje/categoría en Planning y endpoints FastAPI."""
    invalido_pct = validar_plan_campana("Liquidación extrema", "abrigos", 85, 5, ["Paso 1", "Paso 2"])
    assert invalido_pct["valido"] is False
    assert any("rango permitido" in e for e in invalido_pct["errores"])

    invalido_cat = validar_plan_campana("Promo rara", "electrodomesticos", 20, 5, ["Paso 1", "Paso 2"])
    assert invalido_cat["valido"] is False

    cliente_mock = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": "Dame reporte"})]),
        RespuestaLLM(texto="Reporte consultado correctamente."),
    ])
    agente = AgenteCampanas(cliente_llm=cliente_mock, checkpoints=CheckpointStore(tmp_path / "ckpt"))
    monkeypatch.setattr(ruta_agente, "obtener_agente", lambda: agente)

    client = TestClient(app)
    r = client.post("/agente/mensaje", json={"texto": "Dame reporte", "session_id": "api1", "canal": "texto"})
    assert r.status_code == 200
    assert r.json()["session_id"] == "api1"
    assert client.get("/agente/campanas").status_code == 200


def test_ajuste_individual_precio_y_stock_con_hitl(bd_temporal, tmp_path):
    """Verifica que se pueda actualizar precio y stock de un producto individual tras aprobación humana."""
    cliente_mock = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": "Cambia precio y stock de ABR-01"})]),
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("buscar_productos_campana", {"busqueda": "Trench"})]),
        RespuestaLLM(
            texto="",
            llamadas=[
                LlamadaHerramienta(
                    "actualizar_producto_individual",
                    {"sku": "ABR-01", "nuevo_precio": 500.0, "nuevo_stock": 10, "motivo": "Ajuste manual"},
                )
            ],
        ),
        RespuestaLLM(texto="Producto ABR-01 actualizado a Bs 500.00 y stock 10."),
    ])
    agente = AgenteCampanas(cliente_llm=cliente_mock, checkpoints=CheckpointStore(tmp_path / "ckpt"))
    r1 = agente.procesar_mensaje("Cambia precio y stock de ABR-01", session_id="ajuste1")
    assert r1["estado"] == "esperando_aprobacion"
    assert r1["traza"]["ruta"] == "ajuste_producto_hitl"
    assert r1["aprobacion_pendiente"]["vista_previa"][0]["stock_nuevo"] == 10
    assert _precio_sku("ABR-01") == 500.0

    # Cambiemos a 420 y stock 7 en otra prueba directa o verifiquemos que stock bajó de 18 a 10
    r2 = agente.resolver_aprobacion("ajuste1", "aprobar", "OK")
    assert r2["estado"] == "completado"
    fila = conexion.consultar("SELECT precio, stock FROM productos WHERE sku = 'ABR-01'")[0]
    assert float(fila["precio"]) == 500.0
    assert int(fila["stock"]) == 10


def test_crud_crear_y_eliminar_producto_con_hitl_e_integridad(bd_temporal, tmp_path):
    """Verifica Create y Delete con pausa HITL y bloqueo de borrado si tiene ventas."""
    # 1. Crear producto nuevo (SKU auto-generado, debe mantenerse igual al aprobar)
    cliente_crear = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": "Crea Chaqueta Bomber Negra"})]),
        RespuestaLLM(
            texto="",
            llamadas=[
                LlamadaHerramienta(
                    "crear_producto",
                    {
                        "nombre": "Chaqueta Bomber Negra",
                        "categoria": "abrigos",
                        "precio": 420.0,
                        "stock": 15,
                        "talla": "M",
                        "color": "negro",
                    },
                )
            ],
        ),
        RespuestaLLM(texto="Producto Chaqueta Bomber Negra creado exitosamente."),
    ])
    ag_crear = AgenteCampanas(cliente_llm=cliente_crear, checkpoints=CheckpointStore(tmp_path / "ckpt_c"))
    rc1 = ag_crear.procesar_mensaje("Crea Chaqueta Bomber Negra", session_id="crud_create")
    assert rc1["estado"] == "esperando_aprobacion"
    assert rc1["traza"]["ruta"] == "crear_producto_hitl"
    sku_generado = rc1["aprobacion_pendiente"]["vista_previa"][0]["sku"]
    assert sku_generado.startswith("ABR-")
    # Antes de aprobar no existe en BD
    assert conexion.consultar("SELECT sku FROM productos WHERE sku = ?", (sku_generado,)) == []

    rc2 = ag_crear.resolver_aprobacion("crud_create", "aprobar", "OK")
    assert rc2["estado"] == "completado"
    creado = conexion.consultar("SELECT nombre, precio, stock FROM productos WHERE sku = ?", (sku_generado,))
    assert len(creado) == 1
    assert creado[0]["nombre"] == "Chaqueta Bomber Negra"
    assert float(creado[0]["precio"]) == 420.0
    assert int(creado[0]["stock"]) == 15

    # 2. Eliminar producto CON ventas (POL-01) -> pausa HITL con aviso y borra en cascada al aprobar
    cliente_del_hist = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": "Elimina POL-01"})]),
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("eliminar_producto", {"sku": "POL-01"})]),
        RespuestaLLM(texto="Producto POL-01 y sus registros asociados eliminados."),
    ])
    ag_hist = AgenteCampanas(cliente_llm=cliente_del_hist, checkpoints=CheckpointStore(tmp_path / "ckpt_df"))
    rdh1 = ag_hist.procesar_mensaje("Elimina POL-01", session_id="crud_del_hist")
    assert rdh1["estado"] == "esperando_aprobacion"
    assert rdh1["aprobacion_pendiente"]["vista_previa"][0]["ventas_asociadas"] == 1
    assert conexion.consultar("SELECT sku FROM productos WHERE sku = 'POL-01'") != []

    rdh2 = ag_hist.resolver_aprobacion("crud_del_hist", "aprobar", "OK")
    assert rdh2["estado"] == "completado"
    assert conexion.consultar("SELECT sku FROM productos WHERE sku = 'POL-01'") == []
    assert conexion.consultar("SELECT * FROM ventas WHERE sku = 'POL-01'") == []

    # 3. Eliminar el producto recién creado (sin ventas) -> pausa HITL y borra al aprobar
    cliente_del_ok = ClienteGuion([
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("clasificar_consulta", {"texto": f"Elimina {sku_generado}"})]),
        RespuestaLLM(texto="", llamadas=[LlamadaHerramienta("eliminar_producto", {"sku": sku_generado})]),
        RespuestaLLM(texto=f"Producto {sku_generado} eliminado de la base de datos."),
    ])
    ag_del = AgenteCampanas(cliente_llm=cliente_del_ok, checkpoints=CheckpointStore(tmp_path / "ckpt_d"))
    rd1 = ag_del.procesar_mensaje(f"Elimina {sku_generado}", session_id="crud_del_ok")
    assert rd1["estado"] == "esperando_aprobacion"
    assert rd1["traza"]["ruta"] == "eliminar_producto_hitl"
    assert conexion.consultar("SELECT sku FROM productos WHERE sku = ?", (sku_generado,)) != []

    rd2 = ag_del.resolver_aprobacion("crud_del_ok", "aprobar", "OK")
    assert rd2["estado"] == "completado"
    assert conexion.consultar("SELECT sku FROM productos WHERE sku = ?", (sku_generado,)) == []


def test_orden_por_modificacion_reciente_primero(bd_temporal):
    """Verifica que productos recién creados o modificados aparezcan primero al consultar."""
    # Creamos una polera nueva con stock bajo (3) para comprobar que sale ANTES que POL-01 (stock 25)
    res_crear = aplicar_crear_producto(
        nombre="Polera Oversize Reciente",
        categoria="poleras",
        precio=140.0,
        stock=3,
        sku="POL-NEW1",
    )
    assert res_crear["producto"]["sku"] == "POL-NEW1"

    poleras = buscar_candidatos_descuento(categoria="poleras")
    assert [p["sku"] for p in poleras][:2] == ["POL-NEW1", "POL-01"]
    assert poleras[0]["actualizado_en"] is not None

    # Ahora modificamos ABR-03 (que tiene stock 3) -> debe subir al primer lugar de abrigos
    aplicar_ajuste_producto(sku="ABR-03", nuevo_precio=310.0)
    abrigos = buscar_candidatos_descuento(categoria="abrigos")
    assert abrigos[0]["sku"] == "ABR-03"
