@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0_ambiente.bat"

"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 11) else 1)" >nul 2>&1
if errorlevel 1 (
    echo Instalacao Python 3.11 nao encontrada. Execute instalar.bat primeiro.
    pause
    exit /b 1
)

"%VENV_PY%" "%~dp0transcricao.py"

echo.
echo Programa encerrado.
pause
