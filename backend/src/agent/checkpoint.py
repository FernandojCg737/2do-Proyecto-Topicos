"""Persistencia de sesiones y puntos de control (checkpoints) en disco.

Permite conservar el historial conversacional (para repreguntar cuando faltan datos)
y pausar acciones riesgosas en espera de aprobación humana (clic, texto o voz).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

RAIZ_BACKEND = Path(__file__).resolve().parent.parent.parent
DIR_CHECKPOINTS = RAIZ_BACKEND / "artifacts" / "checkpoints"


class CheckpointStore:
    """Almacén JSON por session_id en backend/artifacts/checkpoints/."""

    def __init__(self, directorio: Path = DIR_CHECKPOINTS) -> None:
        self.directorio = directorio
        self.directorio.mkdir(parents=True, exist_ok=True)

    def _ruta(self, session_id: str) -> Path:
        limpio = "".join(c for c in session_id if c.isalnum() or c in "-_")
        if not limpio:
            raise ValueError("session_id inválido")
        return self.directorio / f"{limpio}.json"

    def cargar(self, session_id: str) -> Optional[Dict[str, Any]]:
        ruta = self._ruta(session_id)
        if not ruta.exists():
            return None
        return json.loads(ruta.read_text(encoding="utf-8"))

    def guardar(self, session_id: str, estado: Dict[str, Any]) -> Path:
        ruta = self._ruta(session_id)
        ruta.write_text(json.dumps(estado, indent=2, ensure_ascii=False), encoding="utf-8")
        return ruta

    def eliminar(self, session_id: str) -> None:
        ruta = self._ruta(session_id)
        if ruta.exists():
            ruta.unlink()
