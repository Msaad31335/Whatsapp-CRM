@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Install the project dependencies in .venv using the README setup steps first.
    pause
    exit /b 1
)
echo SkyWave demo will be available at http://127.0.0.1:8787
".venv\Scripts\python.exe" manage.py demo --port 8787
if errorlevel 1 pause

