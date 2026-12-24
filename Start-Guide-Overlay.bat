@echo off
setlocal
set "ROOT=%~dp0"
set "PYW=%ROOT%.ocr-venv\Scripts\pythonw.exe"
set "PY=%ROOT%.ocr-venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] Python virtual environment missing: "%PY%"
    pause
    exit /b 1
)
cd /d "%ROOT%"
if exist "%PYW%" (
    start "" "%PYW%" -X utf8 -m fishing_intelligence.app_main --guide-overlay %*
) else (
    "%PY%" -X utf8 -m fishing_intelligence.app_main --guide-overlay %*
)
endlocal
