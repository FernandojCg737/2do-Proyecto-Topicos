# Proyecto_Topicos
Proyecto integrador de NLP y Machine Learning con API REST y frontend web.

## Estructura de carpetas

```text
Proyecto_Topicos/
├── backend/                 # API REST + pipeline NLP/ML (contenedor asistente-backend)
│   ├── api/                 # FastAPI: rutas, esquemas y servicios
│   ├── src/                 # Lógica de datos, NLP y ML
│   │   ├── data/            # Carga y validación de datos
│   │   ├── nlp/             # Procesamiento de texto (fases 1 a 5)
│   │   ├── models/          # Entrenamiento, evaluación e inferencia (fase 6)
│   │   └── config.yaml      # Parámetros de todo el sistema
│   ├── artifacts/           # Modelo entrenado y métricas
│   ├── notebooks/           # Análisis y experimentos
│   ├── tests/               # Pruebas con pytest
│   ├── requirements.txt
│   ├── Dockerfile
│   └── entrypoint.sh        # Entrena el modelo si falta y levanta la API
├── frontend/                # Aplicación web React + Vite (contenedor asistente-frontend)
│   ├── src/
│   │   ├── api/             # Comunicación con el backend
│   │   └── components/      # Componentes de la interfaz
│   ├── Dockerfile
│   └── nginx.conf
├── database/                # Base de datos y datasets (contenedor asistente-db)
│   ├── init/01_esquema.sql  # Tablas productos, ventas y tienda en PostgreSQL
│   ├── raw/                 # Dataset de intenciones y tienda demo
│   ├── processed/           # Datos preparados
│   ├── ood_val.csv          # Consultas fuera de dominio (calibración)
│   └── ood_test.csv         # Consultas fuera de dominio (prueba)
├── docs/                    # Documentación técnica
├── .github/workflows/       # Verificaciones automáticas
└── docker-compose.yml       # Levanta db, backend y frontend
```

## Ejecución con Docker

```bash
docker compose up --build
```

- Frontend: http://localhost:5173
- API y documentación: http://localhost:8000/docs
- PostgreSQL: `localhost:5433`, base `tienda`, usuario `tienda`, contraseña `tienda`

Más detalles en [docs/DOCKER.md](docs/DOCKER.md).

## Ejecución local (sin Docker)

Requiere Python 3.11 o superior y Node 18 o superior. Sin Docker, el backend usa SQLite (`database/tienda.db`) en lugar de PostgreSQL.

```bash
# Backend
cd backend
python -m venv .venv
.venv\Scripts\activate          # En Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
python -m src.models.train      # Genera artifacts/modelo.joblib y artifacts/metricas.json
python -m pytest
uvicorn api.main:app --reload

# Frontend (en otra terminal)
cd frontend
npm install
npm run dev
```

---

## 2do Proyecto: Agente Gestor de Campañas e Inventario (IA)

- **Versión base del 1er parcial:** commit `e5edca4` (`jleonelf/Proyecto_Topicos`, rama `main`).
- **Caso de uso:** Agente administrador CRUD completo (texto y voz) que consulta inventario/ventas, planifica y aplica campañas de descuento por porcentaje, y crea, modifica o elimina productos sobre la base de datos real, usando el clasificador supervisado del 1er parcial (`modelo.joblib`) como herramienta obligatoria dentro del flujo.
- **Patrones agénticos implementados (`backend/src/agent/`):**
  1. **Tool Use:** `clasificar_consulta` (modelo del 1er parcial + entidades), `listar_resumen_categorias`, `buscar_productos_campana`, `consultar_reporte_ventas`, `consultar_info_tienda`, `registrar_y_validar_plan`, `aplicar_campana_descuento`, `actualizar_producto_individual`, `crear_producto` y `eliminar_producto`.
  2. **Planning:** Validación determinista del plan (`validador_plan.py`: porcentaje permitido entre 5% y 50%, categoría existente en BD, stock mínimo válido y pasos ordenados).
  3. **Human in the Loop:** Política de riesgo en código (`politica_aprobacion.py`) + puntos de control persistentes (`checkpoint.py`) que pausan la ejecución antes de modificar precios o stock en BD, permitiendo aprobar o rechazar por botón, texto o comando de voz.
- **Trazabilidad:** Registro completo por sesión (`traza.py`) con ruta seleccionada, predicción del modelo del 1er parcial, plan validado, herramientas ejecutadas, pausas HITL y errores.

### Configuración del agente (`.env`)

Antes de ejecutar el backend (local o con Docker), copia `.env.example` como `.env` en la raíz del proyecto y coloca tu clave de Gemini:

```bash
cp .env.example .env
# Edita .env y define GEMINI_API_KEY=...
```

### Poblado local (sin Docker) y pruebas del agente

```bash
cd backend
python -m src.data.seed_local                 # Crea y puebla database/tienda.db si está vacía
python -m pytest tests/test_agente_campanas.py -v  # Ejecuta las pruebas reproducibles (5 escenarios obligatorios)
```

### Uso en la interfaz web

1. Inicia el sistema con `docker compose up --build` (o `uvicorn` + `npm run dev`).
2. Abre `http://localhost:5173` y selecciona la pestaña **`[Agente Campañas IA]`**.
3. Puedes interactuar por texto o micrófono 🎙️, aprobar/rechazar cambios en la vista previa y consultar o revertir campañas aplicadas en BD.
