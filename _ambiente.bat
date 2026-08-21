@echo off
rem Python 3.11 e necessario: o backend WASAPI/SoundCard encerra o processo
rem nativamente no Python 3.13 ao iniciar a captura (erro 0xc0000374).
rem O sufixo preserva ambientes antigos e evita reutiliza-los por engano.
set "VENV_DIR=%USERPROFILE%\.ti_venv311"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "VENV_PYW=%VENV_DIR%\Scripts\pythonw.exe"
set "TI_TMP=%USERPROFILE%\.ti_tmp"
