@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0_ambiente.bat"

if not exist "%VENV_PY%" (
    echo Ambiente nao encontrado. Execute instalar.bat primeiro.
    pause
    exit /b 1
)

echo ============================================================
echo  COMPILAR TRANSCRICAO INSTANTANEA
echo ============================================================
echo.
echo O resultado sera uma pasta distribuivel em:
echo   dist\TranscricaoInstantanea
echo.

"%VENV_PY%" -m pip install --upgrade "pyinstaller>=6.15,<7"
if errorlevel 1 goto :erro

"%VENV_PY%" "%~dp0export_tk_resources.py"
if errorlevel 1 goto :erro

"%VENV_PY%" -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --windowed ^
  --onedir ^
  --name TranscricaoInstantanea ^
  --additional-hooks-dir "pyinstaller_hooks" ^
  --runtime-hook "pyinstaller_hooks\rthooks\tk9_runtime.py" ^
  --add-data "config.ini;." ^
  --add-data "build_support\tcl9.0;_tcl_data" ^
  --add-data "build_support\tk9.0;_tk_data" ^
  --add-binary "build_support\tk_binaries\*;." ^
  --collect-all faster_whisper ^
  --collect-all ctranslate2 ^
  --collect-all soundcard ^
  --collect-all pyannote.audio ^
  --collect-all huggingface_hub ^
  --hidden-import scipy.signal ^
  app.py
if errorlevel 1 goto :erro

copy /Y "config.ini" "dist\TranscricaoInstantanea\config.ini" >nul
copy /Y "README.txt" "dist\TranscricaoInstantanea\README.txt" >nul
if not exist "dist\TranscricaoInstantanea\transcricoes" mkdir "dist\TranscricaoInstantanea\transcricoes"

echo.
echo ============================================================
echo  COMPILACAO CONCLUIDA
echo ============================================================
echo Execute:
echo   dist\TranscricaoInstantanea\TranscricaoInstantanea.exe
echo.
echo Para distribuir, envie a pasta TranscricaoInstantanea inteira.
pause
exit /b 0

:erro
echo.
echo A compilacao falhou. Veja a mensagem acima.
pause
exit /b 1
