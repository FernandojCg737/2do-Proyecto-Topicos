"""Política de aprobación por nivel de riesgo (Patrón 09 · Human in the loop).

Esta política vive en código Python (no en el prompt) para garantizar que ninguna
escritura o cambio de precio en la base de datos se ejecute sin aprobación humana.
"""

from enum import Enum
from typing import Any, Dict


class NivelRiesgo(str, Enum):
    AUTOMATICO = "automatico"  # Lecturas, clasificación y validación: corren directo
    APROBAR = "aprobar"        # Escrituras o cambios de precios: pausan al agente


HERRAMIENTAS_LECTURA = frozenset({
    "clasificar_consulta",
    "listar_resumen_categorias",
    "buscar_productos_campana",
    "consultar_info_tienda",
    "consultar_reporte_ventas",
    "registrar_y_validar_plan",
})

HERRAMIENTAS_RIESGOSAS = frozenset({
    "aplicar_campana_descuento",
    "actualizar_producto_individual",
    "crear_producto",
    "eliminar_producto",
})


class PoliticaAprobacion:
    """Evalúa cada llamada a herramienta antes de ejecutarla."""

    def evaluar(self, nombre_herramienta: str, entrada: Dict[str, Any] | None = None) -> NivelRiesgo:
        if nombre_herramienta in HERRAMIENTAS_LECTURA:
            return NivelRiesgo.AUTOMATICO
        if nombre_herramienta in HERRAMIENTAS_RIESGOSAS:
            return NivelRiesgo.APROBAR
        # Por seguridad, cualquier herramienta nueva desconocida requiere aprobación
        return NivelRiesgo.APROBAR
