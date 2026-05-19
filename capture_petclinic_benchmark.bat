@echo off
chcp 65001 >nul
setlocal

cd /d "%~dp0"

python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.10+ 并加入 PATH
    exit /b 1
)

python scripts\run_petclinic_benchmark.py %*
set EXIT_CODE=%ERRORLEVEL%

if not "%EXIT_CODE%"=="0" (
    echo [错误] 基准脚本执行失败，退出码 %EXIT_CODE%
)

exit /b %EXIT_CODE%