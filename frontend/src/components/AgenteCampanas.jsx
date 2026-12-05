import React, { useEffect, useRef, useState } from 'react'
import {
  decidirCampanaAgente,
  enviarMensajeAgente,
  listarCampanasBD,
  reiniciarSesionAgente,
  revertirCampanaBD,
} from '../api/agente.js'
import '../assets/agente.css'

const PRESETS_AGENTE = [
  {
    label: '1. Campaña válida (20% abrigos)',
    texto: 'Arma una campaña del 20% de descuento en la categoría abrigos para productos con stock mayor a 10',
  },
  {
    label: '2. Otra ruta (reporte ventas)',
    texto: 'Dame el resumen de ventas y qué categorías tienen más stock disponible',
  },
  {
    label: '3. Solicitud incompleta',
    texto: 'Quiero lanzar una promoción de temporada en la tienda',
  },
  {
    label: '4. Fuera de alcance',
    texto: '¿Cómo cambio la contraseña del router WiFi?',
  },
  {
    label: '5. Crear producto',
    texto: 'Crea una Chaqueta Bomber Negra talla M en la categoría abrigos a 420 Bs con 15 en stock',
  },
]

export default function AgenteCampanas() {
  const [sessionId, setSessionId] = useState(null)
  const [mensajes, setMensajes] = useState([
    {
      autor: 'agent',
      texto:
        'Hola, soy el Agente Administrador CRUD e IA de Aura Boutique. Pídeme (por escrito o por voz) consultar inventario y ventas, planificar campañas de descuento, o crear, modificar y eliminar productos en la base de datos.',
      estado: 'listo',
    },
  ])
  const [input, setInput] = useState('')
  const [cargando, setCargando] = useState(false)
  const [vozActiva, setVozActiva] = useState(false)
  const [escuchando, setEscuchando] = useState(false)
  const [aprobacionPendiente, setAprobacionPendiente] = useState(null)
  const [planActual, setPlanActual] = useState(null)
  const [trazaActual, setTrazaActual] = useState(null)
  const [campanasBD, setCampanasBD] = useState([])

  const chatRef = useRef(null)
  const recognitionRef = useRef(null)
  const sessionRef = useRef(null)

  useEffect(() => {
    sessionRef.current = sessionId
  }, [sessionId])

  useEffect(() => {
    cargarCampanas()
  }, [])

  useEffect(() => {
    if (chatRef.current) {
      chatRef.current.scrollTop = chatRef.current.scrollHeight
    }
  }, [mensajes, aprobacionPendiente])

  useEffect(() => {
    if (typeof window === 'undefined') return
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!SpeechRecognition) return

    const sr = new SpeechRecognition()
    sr.lang = 'es-ES'
    sr.continuous = false
    sr.interimResults = false

    sr.onresult = (event) => {
      const textoVoz = event.results[0][0].transcript
      setEscuchando(false)
      enviar(textoVoz, 'voz')
    }
    sr.onerror = () => setEscuchando(false)
    sr.onend = () => setEscuchando(false)
    recognitionRef.current = sr
  }, [])

  async function cargarCampanas() {
    try {
      const data = await listarCampanasBD()
      setCampanasBD(data.campanas || [])
    } catch {
      setCampanasBD([])
    }
  }

  function hablar(texto) {
    if (!vozActiva || typeof window === 'undefined' || !('speechSynthesis' in window)) return
    window.speechSynthesis.cancel()
    const limpio = texto.replace(/[*#`_]/g, '')
    const utter = new SpeechSynthesisUtterance(limpio)
    utter.lang = 'es-ES'
    utter.rate = 1.04
    window.speechSynthesis.speak(utter)
  }

  async function enviar(textoDirecto = null, canal = 'texto') {
    const texto = (textoDirecto ?? input).trim()
    if (!texto || cargando) return

    if (textoDirecto === null) setInput('')
    setMensajes((prev) => [...prev, { autor: 'user', texto, canal }])
    setCargando(true)

    try {
      const res = await enviarMensajeAgente(texto, sessionRef.current, canal)
      setSessionId(res.session_id)
      sessionRef.current = res.session_id
      setPlanActual(res.plan || null)
      setAprobacionPendiente(res.aprobacion_pendiente || null)
      setTrazaActual(res.traza || null)

      setMensajes((prev) => [
        ...prev,
        { autor: 'agent', texto: res.respuesta, estado: res.estado },
      ])
      hablar(res.respuesta)

      if (res.campana_aplicada) {
        cargarCampanas()
      }
    } catch (err) {
      setMensajes((prev) => [
        ...prev,
        { autor: 'agent', texto: `Error de comunicación: ${err.message}`, estado: 'error' },
      ])
    } finally {
      setCargando(false)
    }
  }

  async function manejarDecision(decision) {
    if (!sessionRef.current || cargando) return
    setCargando(true)
    setMensajes((prev) => [
      ...prev,
      {
        autor: 'user',
        texto: decision === 'aprobar' ? '✅ Aprobar y aplicar campaña en BD' : '❌ Rechazar campaña',
        canal: 'boton',
      },
    ])

    try {
      const res = await decidirCampanaAgente(
        sessionRef.current,
        decision,
        decision === 'aprobar' ? 'Aprobado desde interfaz web' : 'Rechazado desde interfaz web'
      )
      setAprobacionPendiente(res.aprobacion_pendiente || null)
      setPlanActual(res.plan || null)
      setTrazaActual(res.traza || null)
      setMensajes((prev) => [
        ...prev,
        { autor: 'agent', texto: res.respuesta, estado: res.estado },
      ])
      hablar(res.respuesta)
      cargarCampanas()
    } catch (err) {
      setMensajes((prev) => [
        ...prev,
        { autor: 'agent', texto: `Error al resolver decisión: ${err.message}`, estado: 'error' },
      ])
    } finally {
      setCargando(false)
    }
  }

  async function manejarNuevaSesion() {
    if (sessionRef.current) {
      await reiniciarSesionAgente(sessionRef.current).catch(() => {})
    }
    setSessionId(null)
    sessionRef.current = null
    setAprobacionPendiente(null)
    setPlanActual(null)
    setTrazaActual(null)
    setMensajes([
      {
        autor: 'agent',
        texto: 'Sesión reiniciada. Indícame qué campaña de descuentos o consulta de inventario deseas realizar.',
        estado: 'listo',
      },
    ])
  }

  async function manejarRevertir(campanaId) {
    try {
      await revertirCampanaBD(campanaId)
      await cargarCampanas()
      setMensajes((prev) => [
        ...prev,
        {
          autor: 'agent',
          texto: `↩️ Campaña #${campanaId} revertida: se restauraron los precios originales en la base de datos.`,
          estado: 'completado',
        },
      ])
    } catch (err) {
      alert(err.message)
    }
  }

  function toggleMicrofono() {
    if (!recognitionRef.current) {
      alert('Tu navegador no soporta dictado por voz (usa Chrome o Edge).')
      return
    }
    if (escuchando) {
      recognitionRef.current.stop()
      setEscuchando(false)
    } else {
      setEscuchando(true)
      recognitionRef.current.start()
    }
  }

  const clasificacion = trazaActual?.clasificacion_1er_parcial

  return (
    <div className="agente-shell">
      {/* COLUMNA IZQUIERDA: CHAT + VOZ + HUMAN IN THE LOOP */}
      <section className="agente-card">
        <div className="agente-header">
          <div>
            <h2 className="agente-title">Agente Gestor de Campañas (IA)</h2>
            <div className="agente-subtitle">
              Patrones: Planning + Tool Use (modelo 1er parcial) + Human in the Loop
            </div>
          </div>
          <div className="agente-actions-row">
            <button
              type="button"
              className={`agente-btn-secondary ${vozActiva ? 'active' : ''}`}
              onClick={() => setVozActiva((v) => !v)}
            >
              {vozActiva ? '🔊 Voz activa' : '🔇 Leer respuestas'}
            </button>
            <button type="button" className="agente-btn-secondary" onClick={manejarNuevaSesion}>
              🔄 Nueva sesión
            </button>
          </div>
        </div>

        <div className="agente-presets">
          {PRESETS_AGENTE.map((p) => (
            <button
              key={p.label}
              type="button"
              className="agente-preset-chip"
              onClick={() => enviar(p.texto, 'texto')}
              disabled={cargando}
            >
              {p.label}
            </button>
          ))}
        </div>

        <div className="agente-chat-log" ref={chatRef}>
          {mensajes.map((m, i) => (
            <div key={i} className={`agente-msg ${m.autor}`}>
              <div className="agente-msg-meta">
                {m.autor === 'user'
                  ? `Tú (${m.canal === 'voz' ? '🎙️ voz' : m.canal === 'boton' ? 'botón' : 'texto'})`
                  : `Agente · ${m.estado || 'ok'}`}
              </div>
              {m.texto}
            </div>
          ))}
          {cargando && <div className="agente-msg agent">⏳ Razonando y ejecutando herramientas...</div>}
        </div>

        {aprobacionPendiente && (
          <div className="agente-hitl-box">
            <div className="agente-hitl-title">
              <span>⏸️ Pausa Human in the Loop — Aprobación requerida</span>
              <span>
                {aprobacionPendiente.porcentaje_descuento
                  ? `${aprobacionPendiente.porcentaje_descuento}% OFF · ${aprobacionPendiente.total_productos} SKUs`
                  : `${aprobacionPendiente.nombre_campana || 'Ajuste individual'}`}
              </span>
            </div>
            <div className="agente-table-wrap">
              <table className="agente-table">
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>Producto</th>
                    <th>Stock</th>
                    <th>Precio Antes</th>
                    <th>Precio Nuevo</th>
                  </tr>
                </thead>
                <tbody>
                  {(aprobacionPendiente.vista_previa || []).map((item) => (
                    <tr key={item.sku}>
                      <td>{item.sku}</td>
                      <td>{item.nombre}</td>
                      <td>
                        {item.stock_anterior !== undefined && item.stock_anterior !== item.stock_nuevo ? (
                          <>
                            {item.stock_anterior} → <strong>{item.stock_nuevo}</strong>
                          </>
                        ) : (
                          item.stock
                        )}
                      </td>
                      <td>
                        {aprobacionPendiente.tipo === 'crear_producto'
                          ? '— (Nuevo)'
                          : `Bs ${item.precio_anterior}`}
                      </td>
                      <td>
                        <strong>
                          {aprobacionPendiente.tipo === 'eliminar_producto'
                            ? 'ELIMINAR'
                            : `Bs ${item.precio_nuevo}`}
                        </strong>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="agente-hitl-buttons">
              <button
                type="button"
                className="btn-aprobar"
                onClick={() => manejarDecision('aprobar')}
                disabled={cargando}
              >
                ✅ Aprobar y Aplicar en BD
              </button>
              <button
                type="button"
                className="btn-rechazar"
                onClick={() => manejarDecision('rechazar')}
                disabled={cargando}
              >
                ❌ Rechazar
              </button>
              <span className="agente-subtitle">
                También puedes decir por voz o escribir &quot;aprobar&quot; / &quot;rechazar&quot;.
              </span>
            </div>
          </div>
        )}

        <form
          className="agente-input-bar"
          onSubmit={(e) => {
            e.preventDefault()
            enviar()
          }}
        >
          <button
            type="button"
            className={`agente-mic-btn ${escuchando ? 'listening' : ''}`}
            onClick={toggleMicrofono}
            title="Dictar comando por voz"
          >
            🎙️
          </button>
          <input
            type="text"
            className="agente-input"
            placeholder="Ej: Crea una campaña del 20% en abrigos con stock mayor a 10..."
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={cargando}
          />
          <button type="submit" className="agente-send-btn" disabled={cargando || !input.trim()}>
            Enviar
          </button>
        </form>
      </section>

      {/* COLUMNA DERECHA: TRAZA EN VIVO + PLAN + CAMPAÑAS EN BD */}
      <aside className="agente-side-stack">
        <div className="agente-card">
          <div className="agente-header">
            <div>
              <h3 className="agente-title" style={{ fontSize: '1.15rem' }}>
                Traza Verificable &amp; Patrones
              </h3>
              <div className="agente-subtitle">
                Sesión: {sessionId || 'sin iniciar'}
              </div>
            </div>
          </div>

          <div className="agente-panel-body">
            {trazaActual ? (
              <>
                <div className="traza-pill-row">
                  <span className="traza-pill">Ruta: {trazaActual.ruta}</span>
                  <span className="traza-pill">Vueltas LLM: {trazaActual.vueltas}</span>
                  <span className="traza-pill">Canal: {trazaActual.canal}</span>
                </div>

                {clasificacion && (
                  <div className="traza-box">
                    <h4>1. Clasificador del 1er Parcial (modelo.joblib)</h4>
                    {clasificacion.ok ? (
                      <div>
                        Intención: <strong>{clasificacion.intencion}</strong> (detectada:{' '}
                        <code>{clasificacion.intencion_detectada}</code>, prob:{' '}
                        <strong>{((clasificacion.probabilidad || 0) * 100).toFixed(1)}%</strong>)
                        <div className="traza-json">
                          Entidades: {JSON.stringify(clasificacion.entidades || {})}
                        </div>
                      </div>
                    ) : (
                      <div style={{ color: '#c53030' }}>{clasificacion.error}</div>
                    )}
                  </div>
                )}

                {planActual && (
                  <div className="traza-box">
                    <h4>
                      2. Plan Validado (Patrón Planning) ·{' '}
                      {planActual.validado ? '✅ Válido' : '❌ Inválido'}
                    </h4>
                    <div>
                      <strong>{planActual.nombre_campana}</strong> · {planActual.categoria} ·{' '}
                      {planActual.porcentaje_descuento}% · stock &ge; {planActual.stock_minimo}
                    </div>
                    <ol style={{ paddingLeft: '18px', marginTop: '6px' }}>
                      {(planActual.pasos || []).map((paso, idx) => (
                        <li key={idx}>{paso}</li>
                      ))}
                    </ol>
                  </div>
                )}

                <div className="traza-box">
                  <h4>3. Registro de Herramientas y Eventos ({trazaActual.eventos?.length || 0})</h4>
                  {(trazaActual.eventos || []).map((ev, idx) => (
                    <div
                      key={idx}
                      className={`traza-evento ${
                        ev.nivel_riesgo === 'aprobar' || ev.tipo === 'pausa_hitl'
                          ? 'riesgo-aprobar'
                          : ev.tipo === 'error'
                          ? 'error'
                          : ''
                      }`}
                    >
                      <strong>
                        {ev.tipo === 'herramienta'
                          ? `🔧 ${ev.herramienta} (${ev.nivel_riesgo})`
                          : `📌 ${ev.tipo}`}
                      </strong>
                      <div className="traza-json">
                        {JSON.stringify(ev.argumentos || ev.motivo || ev.mensaje || {}, null, 0)}
                      </div>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <div className="agente-subtitle">
                Envía un mensaje o elige uno de los escenarios de ejemplo para inspeccionar la traza en vivo.
              </div>
            )}
          </div>
        </div>

        <div className="agente-card">
          <div className="agente-header">
            <div>
              <h3 className="agente-title" style={{ fontSize: '1.1rem' }}>
                Campañas Registradas en BD ({campanasBD.length})
              </h3>
              <div className="agente-subtitle">Cambios reales sobre la tabla productos</div>
            </div>
            <button type="button" className="agente-btn-secondary" onClick={cargarCampanas}>
              Actualizar
            </button>
          </div>
          <div className="agente-panel-body" style={{ maxHeight: '220px' }}>
            {campanasBD.length === 0 ? (
              <div className="agente-subtitle">Aún no hay campañas aplicadas en la base de datos.</div>
            ) : (
              campanasBD.map((c) => (
                <div key={c.id} className="campana-item">
                  <div>
                    <div>
                      <strong>#{c.id} {c.nombre}</strong>{' '}
                      <span className={`badge-estado badge-${c.estado}`}>{c.estado}</span>
                    </div>
                    <div className="agente-subtitle">
                      {c.categoria} · {c.porcentaje}% OFF · {c.total_productos} productos
                    </div>
                  </div>
                  {c.estado === 'aplicada' && (
                    <button
                      type="button"
                      className="agente-btn-secondary"
                      onClick={() => manejarRevertir(c.id)}
                    >
                      ↩️ Revertir
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      </aside>
    </div>
  )
}
