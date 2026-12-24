@echo off
setlocal
set "ROOT=%~dp0"
set "PYW=%ROOT%.ocr-venv\Scripts\pythonw.exe"
if not exist "%PYW%" (
    echo [ERROR] Python virtual environment missing: "%PYW%"
    pause
    exit /b 1
)
cd /d "%ROOT%"
start "" "%PYW%" -X utf8 -m fishing_intelligence.app_main %*
endlocal
