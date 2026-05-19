@echo off
chcp 936 >nul
title 智能日志运维系统

echo ============================================
echo    智能日志运维系统 - 一键启动
echo ============================================
echo.

cd /d "%~dp0"

:: 检查 Python 是否存在
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.10+ 并添加到 PATH
    pause
    exit /b 1
)

:: 检查依赖是否已安装
python -c "import fastapi, uvicorn, langgraph" >nul 2>&1
if errorlevel 1 (
    echo [提示] 正在安装项目依赖...
    pip install -r requirements.txt
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请检查 requirements.txt
        pause
        exit /b 1
    )
    echo [完成] 依赖安装成功
    echo.
)

:: 创建必要目录
if not exist "data" mkdir data
if not exist "logs" mkdir logs

:: 检查 Redis（如未运行则启动）
echo [检查] Redis 状态...
D:\Redis\redis\redis-cli.exe ping >nul 2>&1
if errorlevel 1 (
    echo [启动] 正在启动 Redis 服务...
    start /min "" "D:\Redis\redis\redis-server.exe"
    timeout /t 2 /nobreak >nul
    D:\Redis\redis\redis-cli.exe ping >nul 2>&1
    if errorlevel 1 (
        echo [警告] Redis 启动失败，系统将降级为 MySQL 直连模式
    ) else (
        echo [完成] Redis 已启动
    )
) else (
    echo [完成] Redis 已在运行
)
echo.

echo [启动] 服务地址: http://localhost:8000
echo [启动] 按 Ctrl+C 停止服务
echo.

python -m uvicorn src.app.api:app --host 127.0.0.1 --port 8000 --reload

pause
