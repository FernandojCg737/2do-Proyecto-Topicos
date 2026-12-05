"""Cliente LLM desacoplado: Gemini real (google-genai) + ClienteGuion para pruebas offline."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.agent.config_agente import obtener_api_key, obtener_modelo


@dataclass
class LlamadaHerramienta:
    nombre: str
    argumentos: Dict[str, Any]


@dataclass
class RespuestaLLM:
    texto: str
    llamadas: List[LlamadaHerramienta] = field(default_factory=list)
    contenido_modelo: Any = None  # Content serializable para conservar historial y thought_signature


class ClienteGemini:
    """Wrapper limpio sobre el SDK oficial google-genai con soporte de Tool Use."""

    def __init__(self, api_key: Optional[str] = None, modelo: Optional[str] = None) -> None:
        from google import genai

        clave = api_key or obtener_api_key()
        if not clave:
            raise RuntimeError(
                "No se encontró GEMINI_API_KEY en el entorno o archivo .env."
            )
        self.modelo = modelo or obtener_modelo()
        self.client = genai.Client(api_key=clave)

    def completar(
        self,
        mensajes: List[Dict[str, Any]],
        sistema: str,
        esquemas_herramientas: List[Dict[str, Any]],
    ) -> RespuestaLLM:
        from google.genai import types

        declaraciones = [
            types.FunctionDeclaration(
                name=h["name"],
                description=h["description"],
                parameters=h["parameters"],
            )
            for h in esquemas_herramientas
        ]

        contents = [types.Content.model_validate(m) for m in mensajes]
        config = types.GenerateContentConfig(
            system_instruction=sistema,
            tools=[types.Tool(function_declarations=declaraciones)] if declaraciones else None,
            temperature=0.2,
        )

        modelos_intento = [self.modelo]
        for respaldo in ("gemini-3.5-flash", "gemini-3-flash-preview"):
            if respaldo not in modelos_intento:
                modelos_intento.append(respaldo)

        resp = None
        ultimo_error = None
        for idx, modelo_actual in enumerate(modelos_intento):
            try:
                resp = self.client.models.generate_content(
                    model=modelo_actual,
                    contents=contents,
                    config=config,
                )
                break
            except Exception as exc:
                ultimo_error = exc
                msg = str(exc)
                es_transitorio = any(cod in msg for cod in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED"))
                if not es_transitorio or idx == len(modelos_intento) - 1:
                    raise
                time.sleep(1.0)

        if resp is None and ultimo_error is not None:
            raise ultimo_error

        cand = resp.candidates[0] if resp.candidates else None
        contenido_bruto = cand.content if cand else None
        contenido_dict = (
            contenido_bruto.model_dump(mode="json", exclude_none=True)
            if contenido_bruto is not None
            else {"role": "model", "parts": []}
        )

        llamadas = [
            LlamadaHerramienta(nombre=fc.name, argumentos=dict(fc.args or {}))
            for fc in (resp.function_calls or [])
        ]
        # Si hay function_calls, resp.text puede lanzar warning o devolver None; extraemos texto seguro
        partes_texto = []
        if contenido_bruto and contenido_bruto.parts:
            for p in contenido_bruto.parts:
                if getattr(p, "text", None):
                    partes_texto.append(p.text)

        return RespuestaLLM(
            texto="\n".join(partes_texto).strip(),
            llamadas=llamadas,
            contenido_modelo=contenido_dict,
        )


class ClienteGuion:
    """Doble de prueba sin red (como comun/pruebas.py del docente) para pytest determinista."""

    def __init__(self, respuestas: List[RespuestaLLM]) -> None:
        self._respuestas = list(respuestas)
        self.llamadas_recibidas: List[Dict[str, Any]] = []

    def completar(
        self,
        mensajes: List[Dict[str, Any]],
        sistema: str,
        esquemas_herramientas: List[Dict[str, Any]],
    ) -> RespuestaLLM:
        self.llamadas_recibidas.append(
            {"mensajes": mensajes, "sistema": sistema, "herramientas": [h["name"] for h in esquemas_herramientas]}
        )
        if not self._respuestas:
            raise RuntimeError("ClienteGuion se quedó sin respuestas programadas.")
        siguiente = self._respuestas.pop(0)
        if siguiente.contenido_modelo is None:
            parts = []
            if siguiente.texto:
                parts.append({"text": siguiente.texto})
            for ll in siguiente.llamadas:
                parts.append({"function_call": {"name": ll.nombre, "args": ll.argumentos}})
            siguiente.contenido_modelo = {"role": "model", "parts": parts}
        return siguiente
