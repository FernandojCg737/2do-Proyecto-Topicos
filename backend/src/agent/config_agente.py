"""Configuración del agente: carga .env y parámetros de ejecución."""

import os
from pathlib import Path
from dotenv import load_dotenv

RAIZ_BACKEND = Path(__file__).resolve().parent.parent.parent
RAIZ_REPO = RAIZ_BACKEND.parent

# Carga .env desde backend/.env o raíz del repositorio sin sobrescribir variables ya exportadas
for candidato in (RAIZ_BACKEND / ".env", RAIZ_REPO / ".env"):
    if candidato.exists():
        load_dotenv(candidato, override=False)


def obtener_api_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


def obtener_modelo() -> str:
    return os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"


def obtener_max_vueltas() -> int:
    try:
        return max(1, min(12, int(os.environ.get("AGENT_MAX_VUELTAS", "6"))))
    except ValueError:
        return 6
