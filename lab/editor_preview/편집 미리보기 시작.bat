@echo off
setlocal
rem NO FRAME CAT editor preview - uses the Python that NO FRAME CAT installed
set "NFC_HOME="
for /f "tokens=2,*" %%A in ('reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\NoFrameCat" /v InstallLocation 2^>nul ^| find "InstallLocation"') do set "NFC_HOME=%%B"
if not defined NFC_HOME set "NFC_HOME=%LOCALAPPDATA%\NoFrameCat"
set "PY=%NFC_HOME%\runtime\python\pythonw.exe"
if not exist "%PY%" (
  echo NO FRAME CAT must be installed first. Python was not found at:
  echo %PY%
  pause
  exit /b 1
)
start "" "%PY%" "%~dp0app\run_editor.py"
