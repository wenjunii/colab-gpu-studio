@echo off
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
pushd "%~dp0" || exit /b 1
set "STUDIO_PYTHON="
if exist "%~dp0runtime\python\python.exe" set "STUDIO_PYTHON=%~dp0runtime\python\python.exe"
if not defined STUDIO_PYTHON if exist "%~dp0.venv\Scripts\python.exe" set "STUDIO_PYTHON=%~dp0.venv\Scripts\python.exe"
rem Explicit arguments must reach the launcher, including --port and --self-test.
if "%~1"=="" if defined STUDIO_PYTHON (
    "%STUDIO_PYTHON%" -c "import json,urllib.request; o=urllib.request.build_opener(urllib.request.ProxyHandler({})); r=json.load(o.open('http://127.0.0.1:8788/api/health',timeout=2)); assert r.get('application')=='colab-gpu-studio'" >nul 2>&1
    if not errorlevel 1 (
        start "" "http://127.0.0.1:8788/"
        popd
        exit /b 0
    )
)
if exist "%~dp0Colab-GPU-Studio.exe" (
    "%~dp0Colab-GPU-Studio.exe" %*
) else if exist "%~dp0.venv\Scripts\python.exe" (
    set "PYTHONPATH=%~dp0api"
    "%~dp0.venv\Scripts\python.exe" -m app.launcher %*
) else (
    >&2 echo No launcher found. Follow README.md to create .venv and build the source checkout.
    popd
    exit /b 1
)
set "STUDIO_EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %STUDIO_EXIT_CODE%
