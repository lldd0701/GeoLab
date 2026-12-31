@echo off
rem ============================================================
rem  GeoLab Legacy Trame Compatibility Service (Phase 4.x UI)
rem  Binds 127.0.0.1:8766 ONLY
rem  Browser: http://127.0.0.1:8766
rem ============================================================
setlocal
cd /d "%~dp0"

set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [GeoLab] Virtualenv not found: %PY%
    pause
    exit /b 1
)
set "PYTHONPATH=%CD%\src"
set "DEFAULT_BACKEND=numpy"
set "HTTP_PROXY=" & set "HTTPS_PROXY=" & set "ALL_PROXY="

echo [GeoLab] Starting Legacy Trame UI: http://127.0.0.1:8766
echo [GeoLab] Localhost only. Close this window or Ctrl+C to stop.

start "GeoLab Trame Browser" /min cmd /c "timeout /t 6 /nobreak >nul & start "" http://127.0.0.1:8766"

"%PY%" -m src.web_app.main --host 127.0.0.1 --port 8766
pause
