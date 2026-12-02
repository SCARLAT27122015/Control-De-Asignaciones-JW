[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Host.UI.RawUI.WindowTitle = "Sistema de Asignaciones - Vida y Ministerio Cristianos"

# Asegurar que el script se ejecute siempre desde su propia carpeta
Set-Location -LiteralPath $PSScriptRoot

Write-Host "=====================================================================" -ForegroundColor Cyan
Write-Host "   Sistema de Asignaciones (Vida y Ministerio Cristianos)" -ForegroundColor Cyan
Write-Host "=====================================================================" -ForegroundColor Cyan
Write-Host ""

# 1. Evaluar si Python está instalado
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Write-Host "[ERROR CRITICO] Python no está instalado o no se encuentra en el PATH." -ForegroundColor Red
    Write-Host ""
    Write-Host "Por favor instala Python (versión 3.10 o superior) desde:"
    Write-Host "  https://www.python.org/downloads/"
    Write-Host ""
    Write-Host "IMPORTANTE: En la primera pantalla del instalador de Python, marca la casilla:" -ForegroundColor Yellow
    Write-Host "  [X] 'Add Python to PATH' (Agregar Python al PATH)" -ForegroundColor Yellow
    Write-Host ""
    Read-Host "Presiona Enter para salir..."
    exit 1
}

# 2. Evaluar entorno virtual (.venv)
$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host "[PASO 1/2] No se encontró el entorno virtual. Creándolo (.venv)..." -ForegroundColor Yellow
    & python -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $venvPython)) {
        Write-Host ""
        Write-Host "[ERROR] No se pudo crear el entorno virtual. Verifica tus permisos de Windows." -ForegroundColor Red
        Read-Host "Presiona Enter para salir..."
        exit 1
    }
    Write-Host "[OK] Entorno virtual creado exitosamente." -ForegroundColor Green
    Write-Host ""

    Write-Host "[PASO 2/2] Instalando librerías necesarias desde requirements.txt..." -ForegroundColor Yellow
    Write-Host "(Esto puede tardar un par de minutos la primera vez, por favor espera...)" -ForegroundColor Gray
    Write-Host ""
    & $venvPython -m pip install --upgrade pip --quiet
    & $venvPython -m pip install -r requirements.txt
    
    if ($LASTEXITCODE -ne 0) {
        Write-Host ""
        Write-Host "[ERROR] Ocurrió un error al instalar las dependencias con pip." -ForegroundColor Red
        Read-Host "Presiona Enter para salir..."
        exit 1
    }

    Write-Host "[OK] Librerías instaladas con éxito." -ForegroundColor Green
    Write-Host ""
}

# 3. Verificar si existe config.json o GEMINI_API_KEY
$configFile = Join-Path $PSScriptRoot "config.json"
if (-not (Test-Path -LiteralPath $configFile) -and -not $env:GEMINI_API_KEY) {
    Write-Host "[AVISO] No se ha detectado el archivo 'config.json' ni la variable GEMINI_API_KEY." -ForegroundColor Yellow
    Write-Host "Si vas a usar la función de IA para leer fotos/PDFs del tablero,"
    Write-Host "recuerda copiar 'config.example.json' como 'config.json' y pegar tu clave."
    Write-Host ""
}

# 4. Abrir automáticamente el navegador web en segundo plano
Start-Job -ScriptBlock {
    Start-Sleep -Seconds 3
    Start-Process "http://127.0.0.1:5000"
} | Out-Null

Write-Host "[OK] Abriendo la aplicación en tu navegador web (http://127.0.0.1:5000)..." -ForegroundColor Green
Write-Host ""
Write-Host "=====================================================================" -ForegroundColor Cyan
Write-Host " La aplicación está lista y en ejecución." -ForegroundColor Green
Write-Host ""
Write-Host " NOTA: Deja esta ventana abierta mientras uses la aplicación." -ForegroundColor Yellow
Write-Host " Para cerrar la aplicación, simplemente cierra esta ventana." -ForegroundColor Yellow
Write-Host "=====================================================================" -ForegroundColor Cyan
Write-Host ""

# 5. Ejecutar la aplicación Flask con el Python del entorno virtual
& $venvPython app.py

if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "[AVISO] La aplicación se cerró con un error o fue interrumpida." -ForegroundColor Red
    Read-Host "Presiona Enter para salir..."
}
