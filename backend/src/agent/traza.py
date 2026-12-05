"""Registro de trazabilidad de ejecuciones del agente.

Guarda cada decisión, ruta elegida, resultado del modelo del 1er parcial,
plan validado, herramientas ejecutadas, pausas humanas y errores para poder
reproducir cualquier demostración o prueba.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

RAIZ_BACKEND = Path(__file__).resolve().parent.parent.parent
DIR_TRAZAS = RAIZ_BACKEND / "artifacts" / "trazas"


@dataclass
class TrazaAgente:
    """Traza estructurada de un turno o sesión del agente."""

    session_id: str
    entrada_usuario: str
    canal: str = "texto"
    ruta: str = "indefinida"
    vueltas: int = 0
    clasificacion_1er_parcial: Optional[Dict[str, Any]] = None
    plan: Optional[Dict[str, Any]] = None
    pausa_hitl: Optional[Dict[str, Any]] = None
    eventos: List[Dict[str, Any]] = field(default_factory=list)
    errores: List[str] = field(default_factory=list)

    def agregar_evento(self, tipo: str, detalle: Dict[str, Any]) -> None:
        self.eventos.append(
            {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "tipo": tipo,
                **detalle,
            }
        )

    def registrar_herramienta(
        self,
        nombre: str,
        argumentos: Dict[str, Any],
        resultado: Dict[str, Any],
        nivel_riesgo: str = "automatico",
    ) -> None:
        self.agregar_evento(
            "herramienta",
            {
                "herramienta": nombre,
                "nivel_riesgo": nivel_riesgo,
                "argumentos": argumentos,
                "resultado": resultado,
            },
        )
        if nombre == "clasificar_consulta":
            self.clasificacion_1er_parcial = resultado
        if resultado.get("ok") is False and resultado.get("error"):
            self.errores.append(f"[{nombre}] {resultado['error']}")

    def registrar_error(self, mensaje: str) -> None:
        self.errores.append(mensaje)
        self.agregar_evento("error", {"mensaje": mensaje})

    def a_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "entrada_usuario": self.entrada_usuario,
            "canal": self.canal,
            "ruta": self.ruta,
            "vueltas": self.vueltas,
            "clasificacion_1er_parcial": self.clasificacion_1er_parcial,
            "plan": self.plan,
            "pausa_hitl": self.pausa_hitl,
            "eventos": self.eventos,
            "errores": self.errores,
        }

    def guardar(self) -> Path:
        DIR_TRAZAS.mkdir(parents=True, exist_ok=True)
        archivo = DIR_TRAZAS / f"{self.session_id}.json"
        archivo.write_text(json.dumps(self.a_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return archivo
