@echo off
setlocal
cd /d "%~dp0"
if exist "runtime\python.exe" (
    "runtime\python.exe" start.py %*
) else (
    if not exist ".venv\Scripts\python.exe" (
        py -3.12 -m venv .venv || goto fail
    )
    if not exist ".venv\ready" (
        ".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt || goto fail
        echo installed>.venv\ready
    )
    ".venv\Scripts\python.exe" start.py %*
)
if errorlevel 1 goto fail
exit /b 0
:fail
echo Launch failed. See README.md
pause
exit /b 1
