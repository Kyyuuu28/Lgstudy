@echo off
chcp 65001 >nul
setlocal EnableExtensions

cd /d "%~dp0"

set "PYTHON_EXE=python"
if exist "%~dp0venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"

"%PYTHON_EXE%" -m pytest tests\test_security_benchmark.py --benchmark-only --benchmark-sort=mean --benchmark-json data\benchmark_suite_real\performance_reports\pytest_benchmark.json %*

exit /b %ERRORLEVEL%