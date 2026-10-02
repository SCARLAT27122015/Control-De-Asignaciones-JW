@echo off
REM Lanzador automático hacia PowerShell con bypass de directivas de ejecución
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0iniciar_programa.ps1"
if %errorlevel% neq 0 (
    echo.
    echo [ERROR] No se pudo ejecutar el script de PowerShell.
    pause
)
