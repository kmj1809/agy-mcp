@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting agy-mcp bridge... (Press Ctrl+C to stop)
".venv\Scripts\python.exe" bridge.py
echo.
pause
