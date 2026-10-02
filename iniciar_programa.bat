@echo off
chcp 65001 > nul
title Sistema de Asignaciones - Vida y Ministerio Cristianos

echo =====================================================================
echo    Iniciando Sistema de Asignaciones (Vida y Ministerio Cristianos)
echo =====================================================================
echo.

REM Verificar si existe el entorno virtual
if exist .venv\Scripts\python.exe (
    set PYTHON_CMD=.venv\Scripts\python.exe
) else (
    set PYTHON_CMD=python
)

REM Abrir el navegador automáticamente en 3 segundos
start "" cmd /c "timeout /t 3 /nobreak > nul & start http://127.0.0.1:5000"

echo [OK] Abriendo la aplicación en tu navegador web (http://127.0.0.1:5000)...
echo.
echo NOTA: Deja esta ventana abierta mientras uses la aplicación.
echo Para cerrar la aplicación, simplemente cierra esta ventana negra.
echo =====================================================================
echo.

%PYTHON_CMD% app.py

pause
