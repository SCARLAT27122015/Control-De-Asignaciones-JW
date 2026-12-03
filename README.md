# Vida y Ministerio • Gestor Automatizado de Asignaciones y WhatsApp

Aplicación web local (**Flask + Python OOP + SQLite puro**) para administrar el directorio de publicadores, digitalizar tableros semanales de asignaciones (foto/PDF o captura individual), verificar programas oficiales contra `wol.jw.org`, gestionar coberturas/asistencia, consultar gráficas analíticas y automatizar recordatorios por WhatsApp para participantes y presidentes de sala.

---

## 🏗️ Arquitectura del Sistema

La aplicación sigue una arquitectura **orientada a objetos (OOP)** por capas, respaldada 100% por una base de datos local **SQLite** (`SQLiteDatabase` en modo WAL) sin dependencias externas de hojas de cálculo en la nube. `app.py` actúa únicamente como enrutador HTTP hacia servicios desacoplados e inyectados con `AppConfig` y `SQLiteDatabase`.

```mermaid
flowchart TB
    UI["Frontend Web (templates/index.html)<br/>Estilo JW Library · Flujo 1 → 5 + Chart.js"]
    Router["Flask Router (app.py)<br/>Enrutamiento HTTP, respaldos y respuestas JSON"]

    subgraph Config["Configuración"]
        Cfg["AppConfig (config_service.py)<br/>.env + config.json + os.environ"]
    end

    subgraph Services["Servicios OOP"]
        Agenda["AgendaService<br/>(agenda_service.py)"]
        Assign["AssignmentsService<br/>(assignments_service.py)"]
        Matcher["NameMatcherService<br/>(matching_service.py)"]
        Board["BoardExtractorService<br/>(board_extractor_service.py)"]
        Wol["WolManifestService<br/>(wol_service.py)"]
        WA["WhatsAppService<br/>(whatsapp_service.py)"]
        Pres["PresidentsService<br/>(presidents_service.py)"]
        Analytics["AnalyticsService<br/>(analytics_service.py)"]
    end

    subgraph Storage["Persistencia Local SQLite"]
        DB["SQLiteDatabase (db_service.py)<br/>Tablas: publicadores · asignaciones · presidentes"]
    end

    subgraph External["Integraciones Opcionales en Red"]
        Gemini["Google Gemini Vision API"]
        JW["wol.jw.org + wol_manifest.json"]
        WAWeb["WhatsApp Web / PyAutoGUI"]
    end

    UI <-->|REST JSON| Router
    Router --> Cfg & DB
    Router --> Agenda & Assign & Board & Wol & WA & Pres & Analytics
    Agenda & Assign & Pres --> DB
    Assign --> Agenda
    Board --> Matcher & Wol & Gemini & Agenda
    WA --> Matcher & Wol & Agenda & Assign & WAWeb
    Pres --> Matcher & Agenda & Assign
    Analytics --> Matcher & Agenda & Assign
    Wol <--> JW
```

---

## 🗄️ Modelo de Base de Datos SQLite

El archivo local (`vida_ministerio.db` por defecto, configurable en `.env` y excluido de Git) contiene tres tablas indexadas:

```mermaid
erDiagram
    publicadores {
        INTEGER id_todos PK
        TEXT nombre
        TEXT telefono
        TEXT estatus
        TEXT genero
        TEXT created_at
        TEXT updated_at
    }
    asignaciones {
        INTEGER id PK
        TEXT fecha
        TEXT fecha_iso
        TEXT asignacion
        TEXT nombre
        TEXT presento
        TEXT es_titular
        TEXT sala
        TEXT comentarios
        TEXT titulo_programa
        TEXT quien_cubre
        TEXT enlace
        TEXT created_at
        TEXT updated_at
    }
    presidentes {
        INTEGER id PK
        TEXT nombre
        TEXT telefono
        TEXT created_at
        TEXT updated_at
    }
```

---

## 🔄 Flujo de Trabajo y Secuencia

El sistema guía al usuario en 4 pasos secuenciales + consulta histórica:

```mermaid
sequenceDiagram
    actor U as Usuario
    participant W as UI Web (1→5)
    participant API as app.py (Routes)
    participant Svc as Servicios OOP
    participant DB as SQLite (vida_ministerio.db)
    participant WOL as wol.jw.org / Cache

    U->>W: Paso 1 · Revisa o carga publicadores (Agenda)
    W->>API: GET/POST/PUT /api/agenda
    API->>Svc: AgendaService
    Svc->>DB: Consulta / actualiza tabla publicadores

    U->>W: Paso 2 · Sube tablero (PDF/Foto) o asigna manual
    W->>API: POST /api/extract-board o /api/assignments/individual
    API->>Svc: BoardExtractorService / AssignmentsService
    Svc->>WOL: Verifica asignaciones (fuzzy) y adjunta enlaces
    Svc->>DB: Inserta filas en tabla asignaciones

    U->>W: Paso 3 · Genera y envía recordatorios
    W->>API: POST /api/load-assignments + /api/send-single
    API->>Svc: WhatsAppService.process_assignments()
    Svc->>DB: Cruza asignaciones con publicadores y quien_cubre
    Svc-->>W: Mensajes personalizados + enlaces WhatsApp Web

    U->>W: Paso 4 · Envía resumen a Presidentes de Sala
    W->>API: POST /api/presidents/message-preview
    API->>Svc: PresidentsService.build_message()
    Svc->>DB: Lee presidentes + asignaciones + publicadores

    U->>W: Paso 5 · Consulta gráficas, detalle y asistencia
    W->>API: GET /api/analytics + PATCH /api/assignments/attendance
    API->>Svc: AnalyticsService / AssignmentsService
    Svc->>DB: Agrega KPIs y series en < 10 ms
```

---

## 📦 Módulos y Responsabilidades

| Archivo | Clase principal | Responsabilidad |
|---|---|---|
| `app.py` | — *(Router Flask)* | Inicializa `AppConfig`, `SQLiteDatabase` y los servicios; expone rutas HTTP, respaldo `.db` y mapeo de errores JSON. |
| `db_service.py` | `SQLiteDatabase` | Conexiones SQLite (WAL), inicialización de esquema/índices, transacciones atómicas y copias de seguridad (`export_backup_bytes`). |
| `config_service.py` | `AppConfig` | Carga `.env` (`python-dotenv`), `config.json` y variables de entorno; calcula fechas de reunión, idioma, código de país y ruta `.db`. |
| `matching_service.py` | `NameMatcherService` | Emparejamiento exacto, por alias y difuso (*fuzzy*) de nombres contra el directorio oficial. |
| `agenda_service.py` | `AgendaService` | CRUD en `publicadores`, detección de duplicados por nombre/teléfono e importación masiva Excel/CSV (`append`/`overwrite`). |
| `assignments_service.py` | `AssignmentsService` | Gestión de `asignaciones`: alta individual, carga por lote, filtro por semana, paginación (50/pág.), edición, borrado, coberturas (`quien_cubre`) y asistencia (`presento`). |
| `board_extractor_service.py` | `BoardExtractorService` | Extracción multimodal (Gemini Vision) de fotos/PDFs, normalización de asignaciones, emparejamiento y verificación contra `wol_manifest.json`. |
| `wol_service.py` | `WolManifestService` | Scraper y caché local (`wol_manifest.json`) de `wol.jw.org`, búsqueda de semana por rango de fechas y enriquecimiento de enlaces. |
| `whatsapp_service.py` | `WhatsAppService` | Cruce Titular/Ayudante y sustituciones, armado de mensajes con enlaces WOL y automatización de envío en WhatsApp Web. |
| `presidents_service.py` | `PresidentsService` | CRUD en `presidentes` y armado del resumen por sala y fecha respetando asignaciones individuales y coberturas. |
| `analytics_service.py` | `AnalyticsService` | Cálculo de KPIs, series temporales/ranking para Chart.js, filtros por publicador/sala/rol/estado y tabla de detalle. |

---

## ⚙️ Configuración (`.env`, `config.json`)

1. **Variables generales (`.env`)**:
   Copia `.env.example` a `.env` (o edítalo desde el botón **⚙ Ajustes** en la interfaz):

   | Variable | Descripción | Ejemplo |
   |---|---|---|
   | `CONGREGATION_NAME` | Nombre mostrado en encabezado y ajustes | `Balcones del Sur` |
   | `SQLITE_DB_PATH` | Ruta al archivo SQLite local | `vida_ministerio.db` |
   | `COORDINATOR_NAME` | Nombre del superintendente/coordinador | `Diego Francisco` |
   | `COORDINATOR_PHONE` | Teléfono del coordinador | `2227167508` |
   | `MEETING_WEEKDAY` | Día habitual de reunión entre semana | `WEDNESDAY` |
   | `MEETING_WINDOW_DAYS` | Ventana de días sugerida por defecto | `14` |
   | `APP_LANGUAGE` | Idioma de fechas amigables (`es` / `en`) | `es` |
   | `APP_LOCALE` | Locales regionales ordenados por prioridad | `es_ES.UTF-8,Spanish_Spain.1252` |
   | `WHATSAPP_COUNTRY_CODE` | Código telefónico de país sin `+` | `52` |

2. **Secretos (excluidos de Git en `.gitignore`)**:
   - `config.json`: almacena `GEMINI_API_KEY` para lectura de fotos/PDFs de tablero. Usar `config.example.json` como plantilla.

---

## 🚀 Instalación y Ejecución

### Windows (Automático)
Haz clic derecho en **`iniciar_programa.ps1`** y selecciona **Run with PowerShell**. Crea `.venv`, instala `requirements.txt`, levanta Flask en `http://127.0.0.1:5000` y abre el navegador.

### Manual (Terminal)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

---

## 🧪 Pruebas Unitarias

Las pruebas unitarias de la arquitectura OOP, persistencia SQLite en bases temporales, configuración `.env` y rutas Flask se encuentran en `tests/`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
