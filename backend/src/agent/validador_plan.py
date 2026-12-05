"""Validador determinista de planes de campaña (Patrón 02 · Planning).

Verifica las reglas de negocio y viabilidad antes de permitir que el agente
proponga o ejecute cambios de precios en la base de datos.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.data.campanas import resumen_categorias_campana
from src.nlp.normalizacion import normalizar

PORCENTAJE_MIN = 5.0
PORCENTAJE_MAX = 50.0


def validar_plan_campana(
    nombre_campana: str,
    categoria: Optional[str],
    porcentaje_descuento: float,
    stock_minimo: int,
    pasos: List[str],
) -> Dict[str, Any]:
    """Valida un plan propuesto por el LLM contra reglas de negocio reales."""
    errores: List[str] = []
    advertencias: List[str] = []

    nombre_limpio = (nombre_campana or "").strip()
    if len(nombre_limpio) < 3:
        errores.append("El nombre de la campaña debe tener al menos 3 caracteres.")

    try:
        porcentaje = float(porcentaje_descuento)
    except (TypeError, ValueError):
        porcentaje = -1.0
        errores.append("El porcentaje de descuento debe ser un número válido.")

    if not (PORCENTAJE_MIN <= porcentaje <= PORCENTAJE_MAX):
        errores.append(
            f"El porcentaje de descuento ({porcentaje}%) está fuera del rango permitido "
            f"({int(PORCENTAJE_MIN)}% a {int(PORCENTAJE_MAX)}%)."
        )

    try:
        stock_min = int(stock_minimo)
    except (TypeError, ValueError):
        stock_min = -1
        errores.append("El stock mínimo debe ser un número entero.")

    if stock_min < 0:
        errores.append("El stock mínimo no puede ser negativo.")

    if not isinstance(pasos, list) or len(pasos) < 2:
        errores.append("El plan debe detallar al menos 2 pasos ordenados de ejecución.")
    else:
        pasos_limpios = [str(p).strip() for p in pasos if str(p).strip()]
        if len(pasos_limpios) < 2:
            errores.append("Los pasos del plan no pueden estar vacíos.")
    pasos_final = [str(p).strip() for p in (pasos or []) if str(p).strip()]

    # Verifica que la categoría exista realmente en la base de datos (si no es 'todas')
    cat_norm = normalizar(categoria or "").strip()
    cat_resuelta = categoria
    categorias_bd = []
    try:
        categorias_bd = resumen_categorias_campana()
    except Exception as exc:
        advertencias.append(f"No se pudo verificar categorías en BD: {exc}")

    if cat_norm and cat_norm not in ("todas", "all", "general") and categorias_bd:
        cat_singular = cat_norm[:-1] if cat_norm.endswith("s") and len(cat_norm) > 3 else cat_norm
        coincidencias = [
            c["categoria"]
            for c in categorias_bd
            if cat_norm in normalizar(c["categoria"]) or cat_singular in normalizar(c["categoria"])
        ]
        if not coincidencias:
            disponibles = ", ".join(c["categoria"] for c in categorias_bd[:10])
            errores.append(
                f"La categoría '{categoria}' no existe en el catálogo actual. "
                f"Categorías disponibles: {disponibles}."
            )
        else:
            cat_resuelta = coincidencias[0]
            info_cat = next(c for c in categorias_bd if c["categoria"] == cat_resuelta)
            if info_cat["stock_total"] <= 0:
                errores.append(f"La categoría '{cat_resuelta}' no tiene unidades en stock.")

    plan = {
        "nombre_campana": nombre_limpio,
        "categoria": cat_resuelta or "todas",
        "porcentaje_descuento": round(porcentaje, 2) if porcentaje >= 0 else porcentaje_descuento,
        "stock_minimo": stock_min,
        "pasos": pasos_final,
        "validado": len(errores) == 0,
    }

    return {
        "ok": len(errores) == 0,
        "valido": len(errores) == 0,
        "errores": errores,
        "advertencias": advertencias,
        "plan": plan,
    }
