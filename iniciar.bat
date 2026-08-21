@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0_ambiente.bat"

"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 11) else 1)" >nul 2>&1
if errorlevel 1 (
    echo Instalacao nao encontrada. Executando instalar.bat...
    call "%~dp0instalar.bat"
)

"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 11) else 1)" >nul 2>&1
if errorlevel 1 (
    echo Nao foi possivel criar o ambiente Python em:
    echo %VENV_DIR%
    pause
    exit /b 1
)

if exist "%VENV_PYW%" (
    start "" "%VENV_PYW%" "%~dp0app.py"
) else (
    "%VENV_PY%" "%~dp0app.py"
)
