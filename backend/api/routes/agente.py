"""Rutas FastAPI para el Agente Gestor de Campañas de Descuentos (2do Proyecto)."""

from fastapi import APIRouter, HTTPException, status
from fastapi.concurrency import run_in_threadpool

from api.schemas import AgenteDecisionRequest, AgenteMensajeRequest, AgenteMensajeResponse
from src.agent.agente_campanas import AgenteCampanas
from src.data.campanas import listar_campanas, revertir_campana

router = APIRouter(prefix="/agente", tags=["Agente de Campañas"])

_AGENTE_SINGLETON: AgenteCampanas | None = None


def obtener_agente() -> AgenteCampanas:
    """Retorna la instancia compartida del agente (sobreescribible en tests)."""
    global _AGENTE_SINGLETON
    if _AGENTE_SINGLETON is None:
        _AGENTE_SINGLETON = AgenteCampanas()
    return _AGENTE_SINGLETON


@router.post(
    "/mensaje",
    response_model=AgenteMensajeResponse,
    status_code=status.HTTP_200_OK,
    summary="Enviar mensaje (texto o voz) al agente de campañas",
)
async def post_mensaje_agente(solicitud: AgenteMensajeRequest) -> AgenteMensajeResponse:
    agente = obtener_agente()
    resultado = await run_in_threadpool(
        agente.procesar_mensaje,
        solicitud.texto,
        solicitud.session_id,
        solicitud.canal,
    )
    return AgenteMensajeResponse(**resultado)


@router.post(
    "/decidir",
    response_model=AgenteMensajeResponse,
    status_code=status.HTTP_200_OK,
    summary="Aprobar o rechazar una campaña pausada por Human in the loop",
)
async def post_decidir_agente(solicitud: AgenteDecisionRequest) -> AgenteMensajeResponse:
    agente = obtener_agente()
    resultado = await run_in_threadpool(
        agente.resolver_aprobacion,
        solicitud.session_id,
        solicitud.decision,
        solicitud.comentario,
    )
    return AgenteMensajeResponse(**resultado)


@router.get("/campanas", summary="Listar campañas de descuento registradas en BD")
async def get_campanas():
    try:
        return {"campanas": await run_in_threadpool(listar_campanas)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"No se pudieron listar las campañas: {exc}") from None


@router.post("/campanas/{campana_id}/revertir", summary="Revertir precios de una campaña aplicada")
async def post_revertir_campana(campana_id: int):
    try:
        res = await run_in_threadpool(revertir_campana, campana_id)
        return {"ok": True, **res}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"No se pudo revertir la campaña: {exc}") from None


@router.delete("/sesion/{session_id}", summary="Reiniciar el historial de una sesión del agente")
async def delete_sesion_agente(session_id: str):
    agente = obtener_agente()
    agente.checkpoints.eliminar(session_id)
    return {"ok": True, "session_id": session_id}
