@echo off
chcp 65001 >nul
setlocal EnableExtensions

cd /d "%~dp0"

set "PYTHON_EXE=python"
if exist "%~dp0venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"

echo [提示] 请先启动 API 服务，例如运行 start.bat
echo [提示] Locust Web UI: http://localhost:8089

"%PYTHON_EXE%" -m locust -f locustfile.py --host http://127.0.0.1:8000 %*

exit /b %ERRORLEVEL%