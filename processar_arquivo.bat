@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Processar arquivo de audio - Transcricao + Diarizacao

call "%~dp0_ambiente.bat"

if not exist "%VENV_PY%" (
    echo Instalacao nao encontrada. Executando instalar.bat...
    call "%~dp0instalar.bat"
)

if not exist "%VENV_PY%" (
    echo Nao foi possivel encontrar/criar o ambiente Python em:
    echo %VENV_DIR%
    pause
    exit /b 1
)

if "%~1"=="" (
    "%VENV_PY%" "%~dp0processar_arquivo.py"
) else (
    "%VENV_PY%" "%~dp0processar_arquivo.py" "%~1"
)

echo.
echo Programa encerrado.
pause
