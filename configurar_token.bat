@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0_ambiente.bat"

if not exist "%VENV_PY%" (
    echo O ambiente ainda nao foi instalado.
    echo Execute instalar.bat primeiro.
    pause
    exit /b 1
)

start "" "https://huggingface.co/pyannote/speaker-diarization-community-1"
start "" "https://huggingface.co/settings/tokens"

"%VENV_PY%" "%~dp0configurar_token.py"
pause
