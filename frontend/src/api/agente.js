const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

async function parsearJson(response) {
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(data.detalle || data.detail || data.error || `Error HTTP ${response.status}`)
  }
  return data
}

export async function enviarMensajeAgente(texto, sessionId = null, canal = 'texto') {
  const response = await fetch(`${API_BASE_URL}/agente/mensaje`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ texto, session_id: sessionId, canal }),
  })
  return parsearJson(response)
}

export async function decidirCampanaAgente(sessionId, decision, comentario = '') {
  const response = await fetch(`${API_BASE_URL}/agente/decidir`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, decision, comentario }),
  })
  return parsearJson(response)
}

export async function listarCampanasBD() {
  const response = await fetch(`${API_BASE_URL}/agente/campanas`)
  return parsearJson(response)
}

export async function revertirCampanaBD(campanaId) {
  const response = await fetch(`${API_BASE_URL}/agente/campanas/${campanaId}/revertir`, {
    method: 'POST',
  })
  return parsearJson(response)
}

export async function reiniciarSesionAgente(sessionId) {
  if (!sessionId) return { ok: true }
  const response = await fetch(`${API_BASE_URL}/agente/sesion/${encodeURIComponent(sessionId)}`, {
    method: 'DELETE',
  })
  return parsearJson(response)
}
