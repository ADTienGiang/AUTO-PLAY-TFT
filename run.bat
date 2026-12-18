@echo off
cd /d "%~dp0"
set PYTHONPATH=%~dp0src
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m tft_tool.main
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m tft_tool.main
) else (
    python -m tft_tool.main
)
