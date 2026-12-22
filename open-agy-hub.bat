@echo off
cd /d "%~dp0.."

set "AGY_CMD="
where agy >nul 2>&1
if not errorlevel 1 set "AGY_CMD=agy"
if not defined AGY_CMD if exist "%LOCALAPPDATA%\agy\bin\agy.exe" set "AGY_CMD=%LOCALAPPDATA%\agy\bin\agy.exe"
if not defined AGY_CMD (
    echo agy.exe not found.
    pause
    exit /b 1
)

echo Starting agy --hub in %CD% (http://localhost:4400) ...
echo Close this window or press Ctrl+C to stop.
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 2; Start-Process 'http://localhost:4400'"
"%AGY_CMD%" --hub
pause
