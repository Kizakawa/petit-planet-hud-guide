@echo off
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%.ocr-venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] Python virtual environment missing: "%PY%"
    pause
    exit /b 1
)
cd /d "%ROOT%"
"%PY%" -X utf8 -m fishing_intelligence.app_main --self-check --verify-runtime
echo.
pause
endlocal
