"""Definición y registro de herramientas para el agente (Patrón 01 · Tool Use)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List


@dataclass
class Herramienta:
    """Función de Python descrita con esquema JSON para que el LLM pueda invocarla."""

    nombre: str
    descripcion: str
    funcion: Callable[..., Any]
    parametros: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    requeridos: List[str] | None = None

    def a_esquema_gemini(self) -> Dict[str, Any]:
        """Devuelve la declaración en el formato que espera google-genai."""
        requeridos = self.requeridos if self.requeridos is not None else list(self.parametros)
        return {
            "name": self.nombre,
            "description": self.descripcion,
            "parameters": {
                "type": "OBJECT",
                "properties": self.parametros,
                "required": requeridos,
            },
        }

    def ejecutar(self, entrada: Dict[str, Any]) -> Dict[str, Any]:
        """Ejecuta la función Python con argumentos validados y normaliza la respuesta a dict."""
        resultado = self.funcion(**(entrada or {}))
        if isinstance(resultado, dict):
            return resultado
        if isinstance(resultado, str):
            try:
                parsed = json.loads(resultado)
                return parsed if isinstance(parsed, dict) else {"resultado": parsed}
            except json.JSONDecodeError:
                return {"resultado": resultado}
        return {"resultado": resultado}


class RegistroHerramientas:
    """Catálogo central de herramientas disponibles para el agente."""

    def __init__(self) -> None:
        self._herramientas: Dict[str, Herramienta] = {}

    def registrar(self, herramienta: Herramienta) -> None:
        self._herramientas[herramienta.nombre] = herramienta

    def obtener(self, nombre: str) -> Herramienta:
        if nombre not in self._herramientas:
            raise KeyError(f"Herramienta desconocida: '{nombre}'")
        return self._herramientas[nombre]

    def listar_nombres(self) -> List[str]:
        return list(self._herramientas)

    def a_esquemas_gemini(self, permitidas: List[str] | None = None) -> List[Dict[str, Any]]:
        nombres = permitidas if permitidas is not None else list(self._herramientas)
        return [self._herramientas[n].a_esquema_gemini() for n in nombres if n in self._herramientas]
