"""Herramientas de dominio para el Agente Gestor de Campañas de Descuentos."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.agent.herramientas import Herramienta, RegistroHerramientas
from src.agent.validador_plan import validar_plan_campana
from src.data.campanas import (
    aplicar_ajuste_producto,
    aplicar_campana_descuento,
    buscar_candidatos_descuento,
    resumen_categorias_campana,
)
from src.data.inventario import catalogo_para_entidades, datos_tienda, resumen_inventario
from src.models.predict import predecir
from src.nlp.entidades import extraer_entidades


def tool_clasificar_consulta(texto: str) -> Dict[str, Any]:
    """Ejecuta el clasificador real del 1er parcial (modelo.joblib + OOD) y extrae entidades."""
    try:
        pred = predecir(texto)
    except Exception as exc:
        return {
            "ok": False,
            "servicio": "modelo_1er_parcial",
            "error": f"Servicio de predicción no disponible: {exc}",
        }

    try:
        entidades = extraer_entidades(texto, catalogo_para_entidades())
    except Exception:
        entidades = {}

    return {
        "ok": True,
        "servicio": "modelo_1er_parcial",
        "intencion": pred.get("intencion"),
        "intencion_detectada": pred.get("intencion_detectada"),
        "probabilidad": pred.get("probabilidad"),
        "confianza_suficiente": pred.get("confianza_suficiente"),
        "top3": pred.get("top3", []),
        "entidades": entidades,
    }


def tool_listar_resumen_categorias() -> Dict[str, Any]:
    """Devuelve las categorías reales en BD con SKUs, stock total, precios y ventas."""
    try:
        categorias = resumen_categorias_campana()
        return {"ok": True, "total_categorias": len(categorias), "categorias": categorias}
    except Exception as exc:
        return {"ok": False, "error": f"Error al consultar categorías en BD: {exc}"}


def tool_buscar_productos_campana(
    categoria: Optional[str] = None,
    stock_min: int = 1,
    stock_max: Optional[int] = None,
    precio_min: float = 0.0,
    precio_max: Optional[float] = None,
    solo_sin_ventas: bool = False,
    busqueda: Optional[str] = None,
    limite: int = 10,
) -> Dict[str, Any]:
    """Busca productos candidatos en la tabla productos cruzados con ventas."""
    try:
        productos = buscar_candidatos_descuento(
            categoria=categoria,
            stock_min=stock_min,
            stock_max=stock_max,
            precio_min=precio_min,
            precio_max=precio_max,
            solo_sin_ventas=solo_sin_ventas,
            busqueda=busqueda,
            limite=min(max(1, int(limite)), 20),
        )
        return {
            "ok": True,
            "total_encontrados": len(productos),
            "productos": productos,
        }
    except Exception as exc:
        return {"ok": False, "error": f"Error al buscar productos en BD: {exc}"}


def tool_consultar_reporte_ventas() -> Dict[str, Any]:
    """Consulta el resumen general de inventario, ventas por categoría, más vendidos y stock bajo."""
    try:
        resumen = resumen_inventario(umbral_stock=5)
        return {"ok": True, "resumen": resumen}
    except Exception as exc:
        return {"ok": False, "error": f"Error al consultar reportes de ventas: {exc}"}


def tool_consultar_info_tienda() -> Dict[str, Any]:
    """Devuelve la información operativa de la tienda (horarios, envíos, devoluciones, pagos)."""
    try:
        info = datos_tienda()
        if not info:
            return {"ok": False, "error": "No hay información de la tienda cargada en BD."}
        return {"ok": True, "tienda": info}
    except Exception as exc:
        return {"ok": False, "error": f"Error al consultar datos de la tienda: {exc}"}


def tool_registrar_y_validar_plan(
    nombre_campana: str,
    categoria: str,
    porcentaje_descuento: float,
    stock_minimo: int,
    pasos: List[str],
) -> Dict[str, Any]:
    """Registra y valida en código las reglas de negocio del plan de campaña (Patrón Planning)."""
    return validar_plan_campana(
        nombre_campana=nombre_campana,
        categoria=categoria,
        porcentaje_descuento=porcentaje_descuento,
        stock_minimo=stock_minimo,
        pasos=pasos,
    )


def tool_aplicar_campana_descuento(
    nombre_campana: str,
    categoria: str,
    porcentaje_descuento: float,
    skus: List[str],
    motivo: str = "",
) -> Dict[str, Any]:
    """Aplica la campaña de descuento en BD (protegida por Human in the loop)."""
    try:
        resultado = aplicar_campana_descuento(
            nombre=nombre_campana,
            categoria=categoria,
            porcentaje=porcentaje_descuento,
            skus=skus,
            motivo=motivo,
        )
        return {"ok": True, **resultado}
    except Exception as exc:
        return {"ok": False, "error": f"No se pudo aplicar la campaña en BD: {exc}"}


def tool_actualizar_producto_individual(
    sku: str,
    nuevo_precio: Optional[float] = None,
    nuevo_stock: Optional[int] = None,
    motivo: str = "",
) -> Dict[str, Any]:
    """Modifica el precio y/o stock de un SKU individual en BD (protegida por Human in the loop)."""
    try:
        resultado = aplicar_ajuste_producto(
            sku=sku,
            nuevo_precio=nuevo_precio,
            nuevo_stock=nuevo_stock,
            motivo=motivo,
        )
        return {"ok": True, **resultado}
    except Exception as exc:
        return {"ok": False, "error": f"No se pudo actualizar el producto en BD: {exc}"}


def crear_registro_campanas() -> RegistroHerramientas:
    """Construye el registro de herramientas disponibles para el agente."""
    registro = RegistroHerramientas()

    registro.registrar(
        Herramienta(
            nombre="clasificar_consulta",
            descripcion=(
                "OBLIGATORIA al inicio de cada nueva solicitud del usuario. "
                "Ejecuta el clasificador supervisado del 1er parcial (modelo.joblib) y el extractor "
                "de entidades para obtener intención, confianza y entidades del texto."
            ),
            funcion=tool_clasificar_consulta,
            parametros={
                "texto": {"type": "STRING", "description": "Texto exacto ingresado por el usuario."}
            },
            requeridos=["texto"],
        )
    )

    registro.registrar(
        Herramienta(
            nombre="listar_resumen_categorias",
            descripcion="Lista todas las categorías reales de ropa en la BD con cantidad de SKUs, stock total, precios y ventas.",
            funcion=tool_listar_resumen_categorias,
            parametros={},
            requeridos=[],
        )
    )

    registro.registrar(
        Herramienta(
            nombre="buscar_productos_campana",
            descripcion="Busca prendas candidatas para una campaña filtrando por categoría, stock mínimo/máximo, precio y ventas.",
            funcion=tool_buscar_productos_campana,
            parametros={
                "categoria": {"type": "STRING", "description": "Categoría de ropa (ej. abrigos, poleras, jeans). Opcional."},
                "busqueda": {"type": "STRING", "description": "Nombre parcial o SKU del producto (ej. CamelBak, B07HJV92RB). Opcional."},
                "stock_min": {"type": "INTEGER", "description": "Stock mínimo requerido (por defecto 1)."},
                "stock_max": {"type": "INTEGER", "description": "Stock máximo opcional."},
                "precio_min": {"type": "NUMBER", "description": "Precio mínimo en Bs."},
                "precio_max": {"type": "NUMBER", "description": "Precio máximo en Bs."},
                "solo_sin_ventas": {"type": "BOOLEAN", "description": "True para buscar solo productos sin ventas registradas."},
                "limite": {"type": "INTEGER", "description": "Máximo de productos a devolver (entre 1 y 20)."},
            },
            requeridos=[],
        )
    )

    registro.registrar(
        Herramienta(
            nombre="consultar_reporte_ventas",
            descripcion="Obtiene el resumen de inventario, ventas por categoría, top más vendidos y productos con stock bajo.",
            funcion=tool_consultar_reporte_ventas,
            parametros={},
            requeridos=[],
        )
    )

    registro.registrar(
        Herramienta(
            nombre="consultar_info_tienda",
            descripcion="Obtiene horarios, ubicación, envíos, devoluciones y métodos de pago de la tienda.",
            funcion=tool_consultar_info_tienda,
            parametros={},
            requeridos=[],
        )
    )

    registro.registrar(
        Herramienta(
            nombre="registrar_y_validar_plan",
            descripcion=(
                "Valida un plan explícito de campaña de descuentos antes de aplicarlo "
                "(verifica porcentaje entre 5% y 50%, categoría existente en BD y orden de pasos)."
            ),
            funcion=tool_registrar_y_validar_plan,
            parametros={
                "nombre_campana": {"type": "STRING", "description": "Nombre descriptivo de la campaña."},
                "categoria": {"type": "STRING", "description": "Categoría objetivo o 'todas'."},
                "porcentaje_descuento": {"type": "NUMBER", "description": "Porcentaje de descuento (entre 5 y 50)."},
                "stock_minimo": {"type": "INTEGER", "description": "Stock mínimo exigido para incluir productos."},
                "pasos": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Lista ordenada de pasos del plan de ejecución.",
                },
            },
            requeridos=["nombre_campana", "categoria", "porcentaje_descuento", "stock_minimo", "pasos"],
        )
    )

    registro.registrar(
        Herramienta(
            nombre="aplicar_campana_descuento",
            descripcion=(
                "Aplica realmente los descuentos en la base de datos sobre una lista de SKUs. "
                "Esta herramienta activa automáticamente una pausa de aprobación humana antes de escribir."
            ),
            funcion=tool_aplicar_campana_descuento,
            parametros={
                "nombre_campana": {"type": "STRING", "description": "Nombre de la campaña."},
                "categoria": {"type": "STRING", "description": "Categoría de la campaña."},
                "porcentaje_descuento": {"type": "NUMBER", "description": "Porcentaje validado (5 a 50)."},
                "skus": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Lista exacta de SKUs a descontar.",
                },
                "motivo": {"type": "STRING", "description": "Justificación breve de la campaña."},
            },
            requeridos=["nombre_campana", "categoria", "porcentaje_descuento", "skus"],
        )
    )

    registro.registrar(
        Herramienta(
            nombre="actualizar_producto_individual",
            descripcion=(
                "Modifica directamente el precio y/o el stock de un producto individual por su SKU en la base de datos. "
                "Esta herramienta activa automáticamente una pausa de aprobación humana antes de escribir."
            ),
            funcion=tool_actualizar_producto_individual,
            parametros={
                "sku": {"type": "STRING", "description": "SKU exacto del producto en la BD."},
                "nuevo_precio": {"type": "NUMBER", "description": "Nuevo precio en Bs (opcional si solo cambia stock)."},
                "nuevo_stock": {"type": "INTEGER", "description": "Nueva cantidad de stock entero >= 0 (opcional si solo cambia precio)."},
                "motivo": {"type": "STRING", "description": "Motivo del ajuste manual."},
            },
            requeridos=["sku"],
        )
    )

    return registro
