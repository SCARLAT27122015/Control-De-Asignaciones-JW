# Vida y Ministerio • Gestor Automatizado de Asignaciones y WhatsApp

Aplicación web local (Flask + Python OOP + Google Sheets) para administrar el directorio de publicadores, digitalizar tableros semanales de asignaciones (foto/PDF o captura individual), verificar programas oficiales contra `wol.jw.org`, gestionar coberturas/reemplazos y automatizar recordatorios por WhatsApp para participantes y presidentes de sala.

---

## 🏗️ Arquitectura del Sistema

La aplicación sigue una arquitectura **orientada a objetos (OOP)** por capas, donde `app.py` actúa únicamente como enrutador HTTP hacia servicios especializados desacoplados e inyectados con configuración centralizada (`AppConfig`).

```mermaid
flowchart TB
    UI["Frontend Web (templates/index.html)<br/>Estilo JW Library · Flujo 1 → 4"]
    Router["Flask Router (app.py)<br/>Enrutamiento HTTP y manejo JSON"]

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
    end

    subgraph External["Integraciones Externas y Caché"]
        Sheets[("Google Sheets<br/>todos · Asignaciones · Presidentes")]
        Gemini["Google Gemini Vision API"]
        JW["wol.jw.org + wol_manifest.json"]
        WAWeb["WhatsApp Web / PyAutoGUI"]
    end

    UI <-->|REST JSON| Router
    Router --> Cfg
    Router --> Agenda & Assign & Board & Wol & WA & Pres
    Board --> Matcher & Wol & Gemini & Agenda
    WA --> Matcher & Wol & Agenda & Assign & WAWeb
    Pres --> Matcher & Agenda & Assign & Sheets
    Agenda & Assign <--> Sheets
    Wol <--> JW
```

---

## 🔄 Flujo de Trabajo y Secuencia

El sistema guía al usuario en 4 pasos secuenciales:

```mermaid
sequenceDiagram
    actor U as Usuario
    participant W as UI Web (1→4)
    participant API as app.py (Routes)
    participant Svc as Servicios OOP
    participant GS as Google Sheets
    participant WOL as wol.jw.org / Cache

    U->>W: Paso 1 · Revisa o carga publicadores (Agenda)
    W->>API: GET/POST/PUT /api/agenda
    API->>Svc: AgendaService.read_records / create_publisher
    Svc->>GS: Lee / actualiza pestaña 'todos'

    U->>W: Paso 2 · Sube tablero (PDF/Foto) o asigna manual
    W->>API: POST /api/extract-board o /api/assignments/individual
    API->>Svc: BoardExtractorService / AssignmentsService
    Svc->>WOL: Verifica asignaciones (fuzzy) y adjunta enlaces
    Svc->>GS: Escribe filas en pestaña 'Asignaciones'

    U->>W: Paso 3 · Genera y envía recordatorios
    W->>API: POST /api/load-assignments + /api/send-single
    API->>Svc: WhatsAppService.process_assignments()
    Svc->>GS: Cruza 'Asignaciones' con 'todos' y '¿Quién cubre?'
    Svc-->>W: Mensajes personalizados + enlaces WhatsApp Web

    U->>W: Paso 4 · Envía resumen a Presidentes de Sala
    W->>API: POST /api/presidents/message-preview
    API->>Svc: PresidentsService.build_message()
    Svc->>GS: Lee 'Presidentes' + 'Asignaciones' + 'todos'
```

---

## 📦 Módulos y Responsabilidades

| Archivo | Clase principal | Responsabilidad |
|---|---|---|
| `app.py` | — *(Router Flask)* | Inicializa `AppConfig` y los servicios; expone únicamente rutas HTTP y mapeo de errores JSON. |
| `config_service.py` | `AppConfig` | Carga `.env` (`python-dotenv`), `config.json` y variables de entorno; calcula fechas de reunión, idioma, código de país e IDs de hojas. |
| `matching_service.py` | `NameMatcherService` | Emparejamiento exacto, por alias y difuso (*fuzzy*) de nombres contra el directorio oficial. |
| `agenda_service.py` | `AgendaService` | CRUD de publicadores en `'todos'`, detección de duplicados por nombre/teléfono e importación masiva Excel/CSV (`append`/`overwrite`). |
| `assignments_service.py` | `AssignmentsService` | Gestión de `'Asignaciones'`: alta individual, carga por lote, filtro por semana, paginación (50/pág.), edición, borrado y coberturas (`¿Quién cubre?`). |
| `board_extractor_service.py` | `BoardExtractorService` | Extracción multimodal (Gemini Vision) de fotos/PDFs, normalización de asignaciones, emparejamiento y verificación contra `wol_manifest.json`. |
| `wol_service.py` | `WolManifestService` | Scraper y caché local (`wol_manifest.json`) de `wol.jw.org`, búsqueda de semana por rango de fechas y enriquecimiento de enlaces. |
| `whatsapp_service.py` | `WhatsAppService` | Cruce Titular/Ayudante y sustituciones, armado de mensajes con enlaces WOL y automatización de envío en WhatsApp Web. |
| `presidents_service.py` | `PresidentsService` | CRUD en `'Presidentes'` y armado del resumen por sala y fecha respetando asignaciones individuales y coberturas. |
| `analytics_service.py` | `AnalyticsService` | Cálculo de KPIs, series temporales/ranking para Chart.js, filtros por publicador/sala/rol/estado y tabla de detalle (`Historial y Gráficas`). |

---

## ⚙️ Configuración (`.env`, `config.json`, `credentials.json`)

1. **Variables generales (`.env`)**:
   Copia `.env.example` a `.env` (o edítalo desde el botón **⚙ Ajustes** en la interfaz):

   | Variable | Descripción | Ejemplo |
   |---|---|---|
   | `CONGREGATION_NAME` | Nombre mostrado en encabezado y ajustes | `Balcones del Sur` |
   | `GOOGLE_SHEET_ID` | ID de la hoja de Google Sheets | `1LN7rjZMv2a0Tm6K-...` |
   | `SHEET_NAME_ASIGNACIONES` | Pestaña de asignaciones | `Asignaciones` |
   | `SHEET_NAME_AGENDA` | Pestaña de publicadores | `todos` |
   | `SHEET_NAME_PRESIDENTES` | Pestaña de presidentes | `Presidentes` |
   | `COORDINATOR_NAME` | Nombre del superintendente/coordinador | `Diego Francisco` |
   | `COORDINATOR_PHONE` | Teléfono del coordinador | `2227167508` |
   | `MEETING_WEEKDAY` | Día habitual de reunión entre semana | `WEDNESDAY` |
   | `MEETING_WINDOW_DAYS` | Ventana de días sugerida por defecto | `14` |
   | `APP_LANGUAGE` | Idioma de fechas amigables (`es` / `en`) | `es` |
   | `APP_LOCALE` | Locales regionales ordenados por prioridad | `es_ES.UTF-8,Spanish_Spain.1252` |
   | `WHATSAPP_COUNTRY_CODE` | Código telefónico de país sin `+` | `52` |

2. **Secretos y permisos (excluidos de Git en `.gitignore`)**:
   - `config.json`: almacena `GEMINI_API_KEY` (y opcionalmente `GOOGLE_APPS_SCRIPT_URL`). Usar `config.example.json` como plantilla.
   - `credentials.json`: credenciales de Cuenta de Servicio de Google Cloud para lectura/escritura directa en Google Sheets vía `gspread`.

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

Las pruebas unitarias de la arquitectura OOP, configuración `.env`, servicios de negocio y rutas Flask se encuentran en `tests/` (usando mocks para no alterar la hoja real de Google Sheets):

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
