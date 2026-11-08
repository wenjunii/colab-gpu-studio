@echo off
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
"%~dp0runtime\python\python.exe" -c "import json,urllib.request; r=json.load(urllib.request.urlopen('http://127.0.0.1:8788/api/health',timeout=2)); assert r.get('application')=='colab-gpu-studio'" >nul 2>&1
if not errorlevel 1 (
    start "" "http://127.0.0.1:8788/"
    exit /b 0
)
"%~dp0Colab-GPU-Studio.exe" %*
