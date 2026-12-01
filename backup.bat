@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1

if exist "%~dp0runtime\python\python.exe" (
    set "BACKUP_PYTHON=%~dp0runtime\python\python.exe"
    set "PYTHONPATH=%~dp0api;%~dp0runtime\site-packages"
) else if exist "%~dp0.venv\Scripts\python.exe" (
    set "BACKUP_PYTHON=%~dp0.venv\Scripts\python.exe"
    set "PYTHONPATH=%~dp0api"
) else (
    >&2 echo No Python runtime found. See README.md for setup instructions.
    popd
    exit /b 1
)

"%BACKUP_PYTHON%" -B -s -X utf8 "%~dp0scripts\backup.py" %*
set "BACKUP_EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %BACKUP_EXIT_CODE%
