"""Operaciones de base de datos para campañas de descuentos y liquidación."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from src.data.conexion import asegurar_tablas_campanas, consultar, transaccion
from src.nlp.normalizacion import normalizar


def _normalizar_cat(texto: Optional[str]) -> str:
    return normalizar(texto or "").strip()


def resumen_categorias_campana() -> List[Dict[str, Any]]:
    """Devuelve resumen por categoría: SKUs, stock total, precio promedio y ventas."""
    filas = consultar(
        """
        SELECT p.categoria,
               COUNT(*) AS total_skus,
               COALESCE(SUM(p.stock), 0) AS stock_total,
               ROUND(AVG(p.precio), 2) AS precio_promedio,
               ROUND(MIN(p.precio), 2) AS precio_min,
               ROUND(MAX(p.precio), 2) AS precio_max,
               COALESCE(SUM(v.unidades), 0) AS unidades_vendidas
        FROM productos p
        LEFT JOIN (
            SELECT sku, SUM(cantidad) AS unidades
            FROM ventas
            GROUP BY sku
        ) v ON v.sku = p.sku
        GROUP BY p.categoria
        ORDER BY stock_total DESC
        """
    )
    return [
        {
            "categoria": f["categoria"],
            "total_skus": int(f["total_skus"]),
            "stock_total": int(f["stock_total"]),
            "precio_promedio": float(f["precio_promedio"]),
            "precio_min": float(f["precio_min"]),
            "precio_max": float(f["precio_max"]),
            "unidades_vendidas": int(f["unidades_vendidas"]),
        }
        for f in filas
    ]


def buscar_candidatos_descuento(
    categoria: Optional[str] = None,
    stock_min: int = 1,
    stock_max: Optional[int] = None,
    precio_min: float = 0.0,
    precio_max: Optional[float] = None,
    solo_sin_ventas: bool = False,
    busqueda: Optional[str] = None,
    limite: int = 15,
) -> List[Dict[str, Any]]:
    """Busca SKUs reales en la BD que cumplen los criterios de una campaña o búsqueda por nombre."""
    filas = consultar(
        """
        SELECT p.sku, p.nombre, p.categoria, p.talla, p.color, p.precio, p.stock,
               COALESCE(SUM(v.cantidad), 0) AS unidades_vendidas
        FROM productos p
        LEFT JOIN ventas v ON v.sku = p.sku
        GROUP BY p.sku, p.nombre, p.categoria, p.talla, p.color, p.precio, p.stock
        ORDER BY p.stock DESC, unidades_vendidas ASC, p.precio DESC
        """
    )

    cat_objetivo = _normalizar_cat(categoria)
    cat_singular = cat_objetivo[:-1] if cat_objetivo.endswith("s") and len(cat_objetivo) > 3 else cat_objetivo
    termino = _normalizar_cat(busqueda)

    candidatos = []
    for f in filas:
        cat_fila = _normalizar_cat(f["categoria"])
        if cat_objetivo and cat_objetivo not in cat_fila and cat_singular not in cat_fila:
            continue
        if termino:
            nombre_norm = _normalizar_cat(f["nombre"])
            sku_norm = _normalizar_cat(f["sku"])
            if termino not in nombre_norm and termino not in sku_norm:
                continue
        stock = int(f["stock"])
        precio = float(f["precio"])
        vendidas = int(f["unidades_vendidas"])
        if stock < int(stock_min):
            continue
        if stock_max is not None and stock > int(stock_max):
            continue
        if precio < float(precio_min):
            continue
        if precio_max is not None and precio > float(precio_max):
            continue
        if solo_sin_ventas and vendidas > 0:
            continue
        candidatos.append(
            {
                "sku": f["sku"],
                "nombre": f["nombre"],
                "categoria": f["categoria"],
                "talla": f["talla"],
                "color": f["color"],
                "precio": round(precio, 2),
                "stock": stock,
                "unidades_vendidas": vendidas,
            }
        )
        if len(candidatos) >= int(limite):
            break

    return candidatos


def previsualizar_descuento(skus: List[str], porcentaje: float) -> List[Dict[str, Any]]:
    """Calcula la tabla comparativa Antes vs. Después sin modificar la BD."""
    if not skus:
        return []
    marcadores = ",".join("?" for _ in skus)
    filas = consultar(
        f"SELECT sku, nombre, categoria, talla, color, precio, stock FROM productos WHERE sku IN ({marcadores})",
        tuple(skus),
    )
    factor = 1.0 - (float(porcentaje) / 100.0)
    por_sku = {f["sku"]: f for f in filas}
    vista = []
    for sku in skus:
        f = por_sku.get(sku)
        if not f:
            continue
        precio_ant = round(float(f["precio"]), 2)
        precio_nuevo = round(max(0.01, precio_ant * factor), 2)
        vista.append(
            {
                "sku": f["sku"],
                "nombre": f["nombre"],
                "categoria": f["categoria"],
                "talla": f["talla"],
                "color": f["color"],
                "stock": int(f["stock"]),
                "precio_anterior": precio_ant,
                "precio_nuevo": precio_nuevo,
                "ahorro_unitario": round(precio_ant - precio_nuevo, 2),
            }
        )
    return vista


def aplicar_campana_descuento(
    nombre: str,
    categoria: Optional[str],
    porcentaje: float,
    skus: List[str],
    motivo: str = "",
) -> Dict[str, Any]:
    """Aplica el descuento en una transacción atómica y guarda el historial."""
    asegurar_tablas_campanas()
    vista = previsualizar_descuento(skus, porcentaje)
    if not vista:
        raise ValueError("No se encontraron SKUs válidos en la base de datos para aplicar la campaña.")

    ahora = datetime.now().isoformat(timespec="seconds")
    with transaccion() as t:
        campana_id = t.insertar_retornando_id(
            "INSERT INTO campanas_descuento (nombre, categoria, porcentaje, estado, creada_en, motivo) "
            "VALUES (?, ?, ?, 'aplicada', ?, ?)",
            (nombre, categoria or "varias", round(float(porcentaje), 2), ahora, motivo),
        )
        for item in vista:
            t.ejecutar(
                "UPDATE productos SET precio = ? WHERE sku = ?",
                (item["precio_nuevo"], item["sku"]),
            )
            t.ejecutar(
                "INSERT INTO campanas_detalle (campana_id, sku, precio_anterior, precio_nuevo, stock_al_aplicar) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    campana_id,
                    item["sku"],
                    item["precio_anterior"],
                    item["precio_nuevo"],
                    item["stock"],
                ),
            )

    return {
        "campana_id": campana_id,
        "nombre": nombre,
        "categoria": categoria or "varias",
        "porcentaje": round(float(porcentaje), 2),
        "estado": "aplicada",
        "creada_en": ahora,
        "total_productos_actualizados": len(vista),
        "detalle": vista,
    }


def listar_campanas(limite: int = 20) -> List[Dict[str, Any]]:
    """Lista las campañas de descuento registradas en BD."""
    asegurar_tablas_campanas()
    filas = consultar(
        """
        SELECT c.id, c.nombre, c.categoria, c.porcentaje, c.estado, c.creada_en, c.revertida_en, c.motivo,
               COUNT(d.id) AS total_productos
        FROM campanas_descuento c
        LEFT JOIN campanas_detalle d ON d.campana_id = c.id
        GROUP BY c.id, c.nombre, c.categoria, c.porcentaje, c.estado, c.creada_en, c.revertida_en, c.motivo
        ORDER BY c.id DESC
        LIMIT ?
        """,
        (int(limite),),
    )
    return [
        {
            "id": int(f["id"]),
            "nombre": f["nombre"],
            "categoria": f["categoria"],
            "porcentaje": float(f["porcentaje"]),
            "estado": f["estado"],
            "creada_en": str(f["creada_en"]),
            "revertida_en": str(f["revertida_en"]) if f["revertida_en"] else None,
            "motivo": f["motivo"] or "",
            "total_productos": int(f["total_productos"]),
        }
        for f in filas
    ]


def revertir_campana(campana_id: int) -> Dict[str, Any]:
    """Revierte los precios de una campaña aplicada a su valor anterior."""
    asegurar_tablas_campanas()
    cab = consultar("SELECT id, nombre, estado FROM campanas_descuento WHERE id = ?", (int(campana_id),))
    if not cab:
        raise ValueError(f"No existe la campaña #{campana_id}.")
    if cab[0]["estado"] != "aplicada":
        raise ValueError(f"La campaña #{campana_id} ya está en estado '{cab[0]['estado']}'.")

    detalles = consultar(
        "SELECT sku, precio_anterior FROM campanas_detalle WHERE campana_id = ?",
        (int(campana_id),),
    )
    ahora = datetime.now().isoformat(timespec="seconds")
    with transaccion() as t:
        for d in detalles:
            t.ejecutar(
                "UPDATE productos SET precio = ? WHERE sku = ?",
                (float(d["precio_anterior"]), d["sku"]),
            )
        t.ejecutar(
            "UPDATE campanas_descuento SET estado = 'revertida', revertida_en = ? WHERE id = ?",
            (ahora, int(campana_id)),
        )

    return {
        "campana_id": int(campana_id),
        "nombre": cab[0]["nombre"],
        "estado": "revertida",
        "revertida_en": ahora,
        "productos_restaurados": len(detalles),
    }


def previsualizar_ajuste_producto(
    sku: str,
    nuevo_precio: Optional[float] = None,
    nuevo_stock: Optional[int] = None,
) -> Dict[str, Any]:
    """Valida y previsualiza el cambio de precio y/o stock de un SKU individual."""
    sku_limpio = (sku or "").strip()
    if not sku_limpio:
        raise ValueError("Debe especificarse el SKU del producto.")
    if nuevo_precio is None and nuevo_stock is None:
        raise ValueError("Debe indicarse al menos un nuevo precio o un nuevo stock.")

    filas = consultar(
        "SELECT sku, nombre, categoria, talla, color, precio, stock FROM productos WHERE sku = ?",
        (sku_limpio,),
    )
    if not filas:
        raise ValueError(f"No existe ningún producto con SKU '{sku_limpio}'.")

    f = filas[0]
    precio_ant = round(float(f["precio"]), 2)
    stock_ant = int(f["stock"])

    precio_fin = round(float(nuevo_precio), 2) if nuevo_precio is not None else precio_ant
    stock_fin = int(nuevo_stock) if nuevo_stock is not None else stock_ant

    if precio_fin <= 0:
        raise ValueError("El nuevo precio debe ser mayor a 0.")
    if stock_fin < 0:
        raise ValueError("El nuevo stock no puede ser negativo.")

    return {
        "sku": f["sku"],
        "nombre": f["nombre"],
        "categoria": f["categoria"],
        "talla": f["talla"],
        "color": f["color"],
        "stock": stock_fin,
        "stock_anterior": stock_ant,
        "stock_nuevo": stock_fin,
        "precio_anterior": precio_ant,
        "precio_nuevo": precio_fin,
        "ahorro_unitario": round(precio_ant - precio_fin, 2),
    }


def aplicar_ajuste_producto(
    sku: str,
    nuevo_precio: Optional[float] = None,
    nuevo_stock: Optional[int] = None,
    motivo: str = "",
) -> Dict[str, Any]:
    """Actualiza el precio y/o stock de un SKU individual en la base de datos."""
    vista = previsualizar_ajuste_producto(sku=sku, nuevo_precio=nuevo_precio, nuevo_stock=nuevo_stock)
    with transaccion() as t:
        t.ejecutar(
            "UPDATE productos SET precio = ?, stock = ? WHERE sku = ?",
            (vista["precio_nuevo"], vista["stock_nuevo"], vista["sku"]),
        )
    return {
        "actualizado_en": datetime.now().isoformat(timespec="seconds"),
        "motivo": motivo,
        "producto": vista,
    }
