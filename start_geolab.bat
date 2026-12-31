@echo off
rem ============================================================
rem  GeoLab 2.0 Professional Workspace (React + Three.js + Python API)
rem  Binds 127.0.0.1:8765 ONLY (localhost; no LAN / public access)
rem  Browser: http://127.0.0.1:8765
rem  Legacy Trame UI (optional): run start_geolab_trame.bat -> :8766
rem ============================================================
setlocal
cd /d "%~dp0"

set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [GeoLab] Virtualenv not found: %PY%
    echo [GeoLab] Initialize the environment first (see README).
    pause
    exit /b 1
)

set "PYTHONPATH=%CD%\src"
set "DEFAULT_BACKEND=numpy"
set "HTTP_PROXY=" & set "HTTPS_PROXY=" & set "ALL_PROXY="

rem Ensure production frontend bundle exists (auto-build on first run)
if not exist "%CD%\frontend\dist\index.html" (
    echo [GeoLab] Frontend dist not found, building frontend...
    where npm >nul 2>nul
    if %errorlevel%==0 (
        pushd "%CD%\frontend"
        call npm ci
        call npm run build
        popd
    ) else (
        if exist "C:\Program Files\nodejs\npm.cmd" (
            pushd "%CD%\frontend"
            call "C:\Program Files\nodejs\npm.cmd" ci
            call "C:\Program Files\nodejs\npm.cmd" run build
            popd
        ) else (
            echo [GeoLab] ERROR: npm not found. Please install Node.js or build frontend manually.
            pause
            exit /b 1
        )
    )
)

echo [GeoLab] Starting GeoLab 2.0 Workspace: http://127.0.0.1:8765
echo [GeoLab] Localhost only. Close this window or Ctrl+C to stop.
echo.

start "GeoLab Browser" /min cmd /c "timeout /t 4 /nobreak >nul & start "" http://127.0.0.1:8765"

"%PY%" -m src.web_app.api_server --host 127.0.0.1 --port 8765 --root "%CD%"

echo.
echo [GeoLab] GeoLab 2.0 Workspace stopped.
pause
