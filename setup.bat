@echo off
setlocal

echo ==========================================
echo LOL AI Coach - Setup
echo ==========================================

where py >nul 2>&1
if %ERRORLEVEL%==0 (
    set "PYTHON_CMD=py -3"
) else (
    set "PYTHON_CMD=python"
)

%PYTHON_CMD% -m venv .venv
if %ERRORLEVEL% neq 0 (
    echo [ERROR] No se pudo crear el entorno virtual .venv.
    pause
    exit /b 1
)

call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt

if %ERRORLEVEL% neq 0 (
    echo [ERROR] Fallo la instalacion de dependencias.
    pause
    exit /b 1
)

echo.
echo Setup finalizado correctamente.
pause
