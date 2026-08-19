@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0_ambiente.bat"

if not exist "%VENV_PY%" (
    echo Execute instalar.bat primeiro.
    pause
    exit /b 1
)

"%VENV_PY%" "%~dp0listar_dispositivos.py"
pause
