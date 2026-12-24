@echo off
cd /d "%~dp0"
if exist ".ocr-venv\Scripts\pythonw.exe" (
    start "" ".ocr-venv\Scripts\pythonw.exe" -m fishing_intelligence.app_main --guide-overlay
) else (
    ".ocr-venv\Scripts\python.exe" -m fishing_intelligence.app_main --guide-overlay
)
