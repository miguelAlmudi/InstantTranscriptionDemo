@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0_ambiente.bat"

if not exist "%VENV_PY%" (
    echo Instalacao nao encontrada. Executando instalar.bat...
    call "%~dp0instalar.bat"
)

if not exist "%VENV_PY%" (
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
