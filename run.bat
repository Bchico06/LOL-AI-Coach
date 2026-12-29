@echo off
setlocal

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] No existe .venv. Ejecuta setup.bat primero.
    pause
    exit /b 1
)

.venv\Scripts\python.exe main.py
pause
