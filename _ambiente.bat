@echo off
rem Ambiente Python em caminho curto para evitar WinError 206 / MAX_PATH do Windows.
set "VENV_DIR=%USERPROFILE%\.ti_venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "VENV_PYW=%VENV_DIR%\Scripts\pythonw.exe"
set "TI_TMP=%USERPROFILE%\.ti_tmp"
