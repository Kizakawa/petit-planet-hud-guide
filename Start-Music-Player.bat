@echo off
setlocal EnableDelayedExpansion
set "ROOT=%~dp0"
set "PYW="
set "PY="

rem 1. Prefer project-local .ocr-venv if present
if exist "%ROOT%.ocr-venv\Scripts\pythonw.exe" (
    set "PYW=%ROOT%.ocr-venv\Scripts\pythonw.exe"
)
if exist "%ROOT%.ocr-venv\Scripts\python.exe" (
    set "PY=%ROOT%.ocr-venv\Scripts\python.exe"
)

rem 2. Fallback to real pythonw.exe / python.exe on PATH (skip Microsoft Store stub)
if not defined PYW (
    for /f "delims=" %%I in ('where pythonw.exe 2^>nul') do (
        echo %%I | find /I "WindowsApps" >nul
        if errorlevel 1 if not defined PYW set "PYW=%%I"
    )
)
if not defined PY (
    for /f "delims=" %%I in ('where python.exe 2^>nul') do (
        echo %%I | find /I "WindowsApps" >nul
        if errorlevel 1 if not defined PY set "PY=%%I"
    )
)

rem 3. Fallback to standard per-user Python 3.x installs
if not defined PYW (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%~D\pythonw.exe" if not defined PYW set "PYW=%%~D\pythonw.exe"
    )
)
if not defined PY (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%~D\python.exe" if not defined PY set "PY=%%~D\python.exe"
    )
)

cd /d "%ROOT%"
if defined PYW (
    start "" "%PYW%" -X utf8 -m music_player %*
    exit /b 0
)
if defined PY (
    "%PY%" -X utf8 -m music_player %*
    exit /b %ERRORLEVEL%
)

echo [ERROR] Khong tim thay Python 3.11+ (khong phai Microsoft Store stub).
echo Hay cai Python 3.12 tu https://www.python.org/downloads/windows/ va tich Add python.exe to PATH.
pause
exit /b 1
