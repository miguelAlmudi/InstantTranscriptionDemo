@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0_ambiente.bat"

rem Usa uma pasta temporaria curta tambem durante a instalacao.
if not exist "%TI_TMP%" mkdir "%TI_TMP%" >nul 2>&1
set "TEMP=%TI_TMP%"
set "TMP=%TI_TMP%"

echo ============================================================
echo  INSTALADOR - TRANSCRICAO INSTANTANEA COM DIARIZACAO
echo ============================================================
echo.
echo Ambiente Python sera instalado em:
echo   %VENV_DIR%
echo.
echo Isso evita o erro WinError 206 causado por caminhos muito longos.
echo.

set "PYEXE="
for /f "delims=" %%I in ('py -3.11 -c "import sys; print(sys.executable)" 2^>nul') do set "PYEXE=%%I"
if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
)
if not defined PYEXE (
    for /f "delims=" %%I in ('python -c "import sys; assert sys.version_info[:2] == (3, 11); print(sys.executable)" 2^>nul') do set "PYEXE=%%I"
)

if not defined PYEXE (
    echo ERRO: Python nao encontrado.
    echo Instale Python 3.11 64-bit e marque a opcao de adicionar Python ao PATH.
    echo Depois execute este arquivo novamente.
    pause
    exit /b 1
)

"%PYEXE%" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3,11) else 1)"
if errorlevel 1 (
    echo ERRO: e necessario Python 3.11 64-bit.
    echo Python 3.13 nao e compativel com a captura WASAPI usada pelo programa.
    pause
    exit /b 1
)

for /f "delims=" %%I in ('"%PYEXE%" -c "import sys; print(sys.version.split()[0])"') do set "PYVER=%%I"
echo Python: %PYEXE% ^(%PYVER%^)

echo.
echo [1/5] Verificando FFmpeg...
where ffmpeg >nul 2>&1
if errorlevel 1 (
    where winget >nul 2>&1
    if not errorlevel 1 (
        echo FFmpeg nao encontrado. Tentando instalar com WinGet...
        winget install --id Gyan.FFmpeg -e --source winget --accept-source-agreements --accept-package-agreements
    ) else (
        echo AVISO: FFmpeg nao encontrado e WinGet nao esta disponivel.
        echo Instale FFmpeg manualmente antes de usar a diarizacao.
    )
) else (
    echo FFmpeg encontrado.
)

echo.
echo [2/5] Criando ambiente virtual em caminho curto...
if not exist "%VENV_PY%" (
    "%PYEXE%" -m venv "%VENV_DIR%"
    if errorlevel 1 goto :erro
) else (
    echo Ambiente virtual ja existe em %VENV_DIR%.
)

echo.
echo [3/5] Atualizando pip...
"%VENV_PY%" -m pip install --upgrade pip setuptools wheel --no-cache-dir
if errorlevel 1 goto :erro

echo.
echo [4/5] Instalando dependencias Python...
echo Esta etapa pode baixar varios pacotes grandes, incluindo PyTorch.
"%VENV_PY%" -m pip install --no-cache-dir -r "%~dp0requirements.txt"
if errorlevel 1 goto :erro

echo.
echo Testando importacoes principais...
"%VENV_PY%" -c "import torch, torchaudio, soundcard, faster_whisper; import pyannote.audio; print('Dependencias principais OK')"
if errorlevel 1 goto :erro

echo.
echo [5/5] Configuracao do modelo de diarizacao...
echo O navegador sera aberto em duas paginas:
echo - aceite os termos de pyannote/speaker-diarization-community-1
echo - crie um token Hugging Face com permissao de leitura
pause
start "" "https://huggingface.co/pyannote/speaker-diarization-community-1"
start "" "https://huggingface.co/settings/tokens"
"%VENV_PY%" "%~dp0configurar_token.py"

echo.
echo ============================================================
echo INSTALACAO CONCLUIDA
echo ============================================================
echo Ambiente Python: %VENV_DIR%
echo Agora execute iniciar.bat.
echo Para escolher dispositivos, execute listar_dispositivos.bat.
echo.
echo OBSERVACAO: se existir uma pasta .venv dentro do projeto de uma
echo tentativa antiga, ela nao sera mais usada e pode ser apagada.
pause
exit /b 0

:erro
echo.
echo ============================================================
echo ERRO DURANTE A INSTALACAO
echo ============================================================
echo Ambiente utilizado: %VENV_DIR%
echo Temporarios: %TI_TMP%
echo.
echo Se ainda aparecer WinError 206, mova a pasta do projeto para
echo C:\TI e execute instalar.bat novamente. A alternativa e habilitar
echo Win32 Long Paths no Windows.
pause
exit /b 1
