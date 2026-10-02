# 📖 Manual de Uso e Instalación
## Sistema Automatizado de Asignaciones y Recordatorios
### Congregación Balcones del Sur — Reunión Vida y Ministerio Cristianos

---

Este programa fue diseñado para ahorrarte tiempo cada semana en dos tareas clave:
1. **Cargar el tablero semanal:** Tomas una foto o descargas el PDF del programa de la reunión y la Inteligencia Artificial extrae automáticamente los nombres, las asignaciones con sus números y salas, emparejándolos con la lista oficial para pegarlos en Google Sheets con un solo clic (`Ctrl + V`).
2. **Enviar los recordatorios de WhatsApp:** Lee las asignaciones registradas en Google Sheets, identifica quién es el titular, quién es el ayudante o quién cubre una asignación, redacta un mensaje personalizado y automatiza el envío en WhatsApp Web.

---

## 📌 Requisitos Previos en la Computadora

Para que el programa funcione correctamente en cualquier computadora con Windows:

1. **Tener instalado Python (versión 3.10 o superior):**
   - Puedes descargarlo gratis desde [python.org](https://www.python.org/downloads/).
   - ⚠️ **MUY IMPORTANTE durante la instalación:** En la primera ventana que aparezca, marca la casilla que dice **"Add Python to PATH"** (Agregar Python a la variable de entorno) antes de pulsar *Install Now*.
2. **Tener Google Chrome o Microsoft Edge:**
   - Con tu sesión de **WhatsApp Web** (`web.whatsapp.com`) abierta y conectada.
3. **Tener acceso a la hoja de Google Sheets de la congregación:**
   - La hoja debe tener permisos de acceso de **"Cualquier persona con el enlace puede ser lector"** para que el sistema pueda leer las pestañas `Asignaciones` y `todos`.
4. **Tener una Clave de API de Google Gemini (Gratuita):**
   - Esta clave es el "permiso" para que la Inteligencia Artificial lea y entienda las fotos o PDFs del tablero. A continuación te explicamos paso a paso cómo obtenerla.

---

## 🔑 Paso a Paso: Cómo Obtener tu Propia Clave de Google Gemini (100% Gratis)

No necesitas pagar nada. Google ofrece un plan gratuito que cubre con creces el uso de las reuniones del año.

### Paso 1: Ingresar a Google AI Studio
1. Abre tu navegador web y entra al siguiente enlace:
   👉 **[https://aistudio.google.com/](https://aistudio.google.com/)**
2. Inicia sesión con tu cuenta personal de Google (Gmail).

### Paso 2: Aceptar los Términos
- Si es la primera vez que entras, te aparecerá una ventana de bienvenida pidiéndote aceptar los términos y condiciones del servicio. Marca las casillas requeridas y haz clic en **"Accept"** o **"Continue"**.

### Paso 3: Crear la Clave de API
1. En la esquina superior izquierda o en el menú lateral, verás un botón azul que dice **"Get API key"** (Obtener clave de API). Haz clic en él.
2. En la siguiente pantalla, pulsa el botón **"Create API key"** (Crear clave de API).
3. Aparecerá una ventanita preguntándote por un proyecto:
   - Puedes elegir la opción por defecto: **"Create API key in new project"** (Crear en un nuevo proyecto) o seleccionar un proyecto existente.
4. Pulsa **"Create"**. En unos segundos aparecerá tu clave (es una serie larga de letras y números que suele empezar con `AIzaSy...`).

### Paso 4: Copiar la Clave
- Haz clic en el botón **"Copy"** (Copiar) que aparece al lado de la clave.
- 💡 *Consejo:* Guárdala también en un bloc de notas seguro en tu computadora por si la necesitas más adelante.

---

## ⚙️ Configuración Inicial en la Computadora

Una vez que tengas la carpeta del programa en tu equipo:

### 1. Guardar tu Clave de API en el programa
1. Dentro de la carpeta de los archivos, busca el archivo llamado **`config.example.json`**.
2. Haz una copia de ese archivo y renómbralo a **`config.json`**.
3. Ábrelo con el Bloc de Notas. Verás lo siguiente:
   ```json
   {
     "GEMINI_API_KEY": "PEGA_AQUI_TU_CLAVE_DE_GEMINI"
   }
   ```
4. Reemplaza el texto `PEGA_AQUI_TU_CLAVE_DE_GEMINI` con tu clave que copiaste en el paso anterior.
   *Ejemplo:*
   ```json
   {
     "GEMINI_API_KEY": "AIzaSyD-xxxxxxxxxxxxxxxxxxxxxxxxx"
   }
   ```
5. Guarda el archivo (`Ctrl + G`) y ciérralo.

### 2. Entorno y Librerías (¡100% Automático con PowerShell!)
¡No necesitas abrir consolas ni escribir comandos raros! El sistema cuenta con un motor en **PowerShell (`iniciar_programa.ps1`)** que se encarga de todo por ti:
- Si detecta que es la primera vez que abres el programa en esa computadora, creará automáticamente el entorno virtual (`.venv`) e instalará todas las librerías necesarias de `requirements.txt`.
- Una vez finalizada la instalación inicial, abrirá automáticamente la aplicación web en tu navegador.

---

## 🚀 Cómo Iniciar el Programa

Tienes dos formas muy sencillas de abrir la aplicación usando **PowerShell**:

### Opción 1 (La más fácil - Doble clic):
1. Ve a la carpeta del programa.
2. Haz **doble clic en el archivo `iniciar_programa.bat`**.
3. Este archivo lanzará automáticamente la ventana de **PowerShell** con los permisos necesarios (`ExecutionPolicy Bypass`) para que Windows no te ponga ninguna traba.

### Opción 2 (Directo con PowerShell):
1. Haz **clic derecho** sobre el archivo **`iniciar_programa.ps1`**.
2. Selecciona la opción **"Ejecutar con PowerShell"** (Run with PowerShell).

---

### ¿Qué verás al iniciar?
1. Se abrirá la ventana de **PowerShell** mostrando mensajes con texto en color cian y verde verificando que todo esté en orden.
2. Después de 3 segundos, **se abrirá automáticamente tu navegador web** en la dirección:
   👉 `http://127.0.0.1:5000`
3. ⚠️ **Regla importante:** Mantén abierta la ventana de PowerShell mientras uses la aplicación. Cuando termines de trabajar y quieras cerrar el programa, simplemente cierra esa ventana.

---

## 📋 Guía de Uso de la Aplicación Web

La aplicación tiene dos pestañas principales en la parte superior:

---

### MÓDULO 1: 📷 Cargar Tablero Semanal (IA)

Úsalo cada vez que recibas el programa semanal de asignaciones para pasarlo a Google Sheets.

1. **Subir el programa:**
   - Toma una foto clara o usa el archivo PDF del tablero de asignaciones de la semana.
   - Arrastra el archivo al recuadro verde con la nube o haz clic sobre él para seleccionarlo desde tu computadora.
2. **Procesar con IA:**
   - Haz clic en el botón verde grande: **"Analizar y Emparejar Asignaciones con IA"**.
   - El sistema enviará el documento a Google Gemini, extraerá:
     - La fecha de la reunión (formato `MM/DD/YYYY`).
     - El número y nombre de cada asignación (ej. `3 Lectura de la Biblia`, `4 Empiece conversaciones`, `5 Empiece conversaciones`, `6 Haga revisitas`, `7 Haga discípulos`).
     - Los hermanos asignados a la *Sala Principal* y a la *Segunda Sala*.
   - Automáticamente comparará cada nombre contra la lista oficial de la congregación (pestaña `todos`).
3. **Revisar la tabla de resultados:**
   - La tabla te mostrará todas las filas generadas.
   - Si un nombre no coincidió al 100% pero el sistema encontró una coincidencia muy cercana, lo emparejará y te mostrará una insignia azul explicándolo.
   - Si algún nombre aparece marcado en amarillo (porque fue escrito muy diferente en el tablero), puedes hacer clic en su casilla y escribir para seleccionar al hermano correcto desde una lista desplegable.
4. **Pasar los datos a Google Sheets:**
   - Haz clic en el botón verde superior: **"Copiar para Google Sheets (Ctrl+V)"**.
   - Aparecerá un aviso verde que dice *"¡Copiado al portapapeles!"*.
   - Abre tu hoja de cálculo de Google Sheets en la pestaña **`Asignaciones`**.
   - Haz clic en la primera celda vacía de la columna **A** (Fecha) debajo de tus datos anteriores.
   - Presiona las teclas **`Ctrl` + `V`** en tu teclado.
   - ¡Listo! Todas las columnas (`Fecha`, `Asignación`, `Nombre`, `Es titular`, `Sala`, `Titulo en el Programa`, etc.) se pegarán exactamente en sus lugares correspondientes sin alterar fórmulas ni colores.

---

### MÓDULO 2: 💬 Recordatorios WhatsApp

Úsalo para enviar los recordatorios a los hermanos que tienen asignación en la reunión próxima.

1. **Definir el rango de fechas:**
   - El programa sugiere de forma automática la fecha del miércoles de reunión más próximo. Si necesitas enviar recordatorios de una fecha específica, puedes cambiarla en los campos de fecha.
2. **Cargar asignaciones:**
   - Haz clic en **"Cargar Asignaciones"**.
   - El sistema consultará tu hoja de Google Sheets, cruzará a los titulares con sus ayudantes y detectará si alguien canceló y tiene un sustituto en la columna `¿Quién cubre?`.
3. **Revisar los mensajes:**
   - Verás tarjetas ordenadas por sala con el nombre del publicador, su rol, su teléfono y el mensaje redactado listo para enviar.
   - Puedes hacer clic en **"Ver mensaje"** para leer la vista previa exacta tal como le llegará por WhatsApp.
4. **Enviar recordatorios:**
   - Puedes enviar uno por uno con el botón **"Enviar Recordatorio"** de cada tarjeta, o enviarlos todos juntos con el botón superior **"Enviar Todos los Recordatorios"**.
   - ⚠️ **ATENCIÓN DURANTE EL ENVÍO AUTOMÁTICO:**
     - El programa abrirá una pestaña en tu navegador con WhatsApp Web.
     - Esperará unos segundos a que cargue el chat.
     - Detectará automáticamente el botón verde de enviar o presionará Enter.
     - **No toques el ratón ni el teclado** mientras se esté realizando el envío de un mensaje para no desviar el foco de la pantalla.

---

## ❓ Preguntas Frecuentes y Solución de Problemas

### 1. La aplicación dice: *"No se encontró la clave GEMINI_API_KEY"*
- Asegúrate de haber creado el archivo `config.json` dentro de la carpeta del programa y de haber pegado tu clave dentro de las comillas:
  `"GEMINI_API_KEY": "TU_CLAVE_AQUI"`.
- Guarda el archivo y reinicia el programa cerrando la ventana de PowerShell y volviendo a abrir `iniciar_programa.bat`.

### 2. Al hacer clic en "Copiar para Google Sheets" y pegar en Sheets, los datos se pegan en una sola columna:
- Asegúrate de hacer clic únicamente **una vez** sobre la celda donde vas a pegar (por ejemplo en la celda `A15`), y presionar `Ctrl + V`.
- *No hagas doble clic* dentro de la celda (si el cursor queda parpadeando dentro de la celda, todo se pegará como texto en una sola casilla).

### 3. WhatsApp Web abre el chat pero no envía el mensaje:
- Si tu conexión a internet es algo lenta y WhatsApp Web tarda en abrir, puedes aumentar el **"Tiempo de espera de carga"** en la configuración de la pantalla de 18 a 22 o 25 segundos para darle suficiente tiempo a la página antes de presionar enviar.
- Verifica que WhatsApp Web ya tenga la sesión iniciada previamente en tu navegador predeterminado.

### 4. Al abrir el programa la ventana muestra un error o se detiene:
- Si PowerShell muestra un mensaje en rojo diciendo que Python no se encontró, significa que Python no está instalado en la computadora o no se marcó la casilla *"Add Python to PATH"* durante la instalación. Vuelve a ejecutar el instalador de Python, elige *"Modify"* (Modificar) y asegúrate de marcar dicha opción.
- Puedes iniciar el sistema dando doble clic en **`iniciar_programa.bat`** o haciendo clic derecho en **`iniciar_programa.ps1`** -> *"Ejecutar con PowerShell"*.

---

*Manual elaborado para Balcones del Sur — Vida y Ministerio Cristianos.*
