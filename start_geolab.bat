@echo off
rem ============================================================
rem  GeoLab Web Workbench one-click launcher (Phase 4.1)
rem  Binds 127.0.0.1:8765 ONLY (localhost; no LAN / public access)
rem  Browser: http://127.0.0.1:8765
rem ============================================================
setlocal
cd /d "%~dp0"

set "PY=E:\GeoLab\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [GeoLab] Virtualenv not found: %PY%
    echo [GeoLab] Initialize the environment first (see README).
    pause
    exit /b 1
)

echo [GeoLab] Starting Web Workbench: http://127.0.0.1:8765
echo [GeoLab] Localhost only. Close this window or Ctrl+C to stop.
echo.

rem Open default browser after 4s (runs in parallel with the server)
start "GeoLab Browser" /min cmd /c "timeout /t 4 /nobreak >nul & start "" http://127.0.0.1:8765"

"%PY%" -m src.web_app.main --host 127.0.0.1 --port 8765

echo.
echo [GeoLab] Web Workbench stopped.
pause
