@echo off
chcp 65001 > nul
title Sistema de Asignaciones - Vida y Ministerio Cristianos

REM Asegurar que el script se ejecute siempre desde su propia carpeta
cd /d "%~dp0"

echo =====================================================================
echo    Sistema de Asignaciones (Vida y Ministerio Cristianos)
echo =====================================================================
echo.

REM 1. Evaluar si Python está instalado y en el PATH
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR CRITICO] Python no está instalado o no se encuentra en el PATH.
    echo.
    echo Por favor instala Python (versión 3.10 o superior) desde:
    echo   https://www.python.org/downloads/
    echo.
    echo ⚠️ RECUERDA: En la primera pantalla del instalador de Python,
    echo marca obligatoriamente la casilla:
    echo   [X] "Add Python to PATH" (Agregar Python al PATH)
    echo.
    pause
    exit /b 1
)

REM 2. Evaluar si existe el entorno virtual (.venv)
if not exist ".venv\Scripts\python.exe" (
    echo [PASO 1/2] No se encontró el entorno virtual. Creándolo (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo.
        echo [ERROR] No se pudo crear el entorno virtual. Verifica tus permisos de Windows.
        pause
        exit /b 1
    )
    echo [OK] Entorno virtual creado exitosamente.
    echo.

    echo [PASO 2/2] Instalando librerías necesarias desde requirements.txt...
    echo (Esto puede tardar un par de minutos la primera vez, por favor espera...)
    echo.
    .venv\Scripts\python.exe -m pip install --upgrade pip >nul 2>&1
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo [ERROR] Ocurrió un error al instalar las dependencias con pip.
        pause
        exit /b 1
    )
    echo [OK] Librerías instaladas con éxito.
    echo.
)

REM 3. Verificar si existe config.json o GEMINI_API_KEY
if not exist "config.json" (
    if not defined GEMINI_API_KEY (
        echo [AVISO] No se ha detectado el archivo 'config.json'.
        echo Si vas a usar la función de IA para leer fotos/PDFs del tablero,
        echo recuerda copiar 'config.example.json' como 'config.json' y pegar tu clave.
        echo.
    )
)

REM 4. Abrir automáticamente el navegador web en 3 segundos
start "" cmd /c "timeout /t 3 /nobreak > nul & start http://127.0.0.1:5000"

echo [OK] Abriendo la aplicación en tu navegador web (http://127.0.0.1:5000)...
echo.
echo =====================================================================
echo  La aplicación está lista y en ejecución.
echo.
echo  NOTA: Deja esta ventana abierta mientras uses la aplicación.
echo  Para cerrar la aplicación, simplemente cierra esta ventana negra.
echo =====================================================================
echo.

REM 5. Ejecutar la aplicación Flask con el Python del entorno virtual
.venv\Scripts\python.exe app.py

if errorlevel 1 (
    echo.
    echo [AVISO] La aplicación se cerró con un error o fue interrumpida.
    pause
)
