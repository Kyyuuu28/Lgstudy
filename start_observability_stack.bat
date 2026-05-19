@echo off
setlocal
chcp 65001 >nul

title LangGraph Observability Stack

cd /d "%~dp0"

set "COMPOSE_DIR=%CD%\external\spring-petclinic-microservices"
set "COMPOSE_FILE=%COMPOSE_DIR%\docker-compose.yml"
set "PYTHON_EXE=%CD%\venv\Scripts\python.exe"
set "MONITORING_STATUS=enabled"
set "GRAFANA_IMAGE=grafana/grafana:10.4.3"
set "PROMETHEUS_IMAGE=prom/prometheus:v2.4.2"

if not exist "%COMPOSE_FILE%" (
    echo [警告] 未找到 docker compose 文件: %COMPOSE_FILE%
    echo [警告] 将跳过 Prometheus 和 Grafana，只启动 FastAPI
    set "MONITORING_STATUS=disabled"
)

if /i "%MONITORING_STATUS%"=="enabled" (
    where docker >nul 2>&1
    if errorlevel 1 (
        echo [警告] 未找到 Docker，将跳过 Prometheus 和 Grafana，只启动 FastAPI
        set "MONITORING_STATUS=disabled"
    )
)

if /i "%MONITORING_STATUS%"=="enabled" (
    docker compose version >nul 2>&1
    if errorlevel 1 (
        echo [警告] 当前 Docker 不支持 docker compose 子命令，将只启动 FastAPI
        set "MONITORING_STATUS=disabled"
    )
)

if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo ============================================
echo  LangGraph Prometheus + Grafana + FastAPI
echo ============================================
echo.
if /i "%MONITORING_STATUS%"=="enabled" (
    echo [0/3] 预拉监控镜像 ...
    call :ensure_image "%GRAFANA_IMAGE%"
    if errorlevel 1 echo [警告] Grafana 基础镜像预拉失败，稍后将继续尝试 docker compose build/up
    call :ensure_image "%PROMETHEUS_IMAGE%"
    if errorlevel 1 echo [警告] Prometheus 基础镜像预拉失败，稍后将继续尝试 docker compose build/up
    echo.
    echo [1/3] 启动 Prometheus 与 Grafana ...
    pushd "%COMPOSE_DIR%"
    docker compose up -d prometheus-server grafana-server
    if errorlevel 1 (
        popd
        echo [警告] 监控容器启动失败，将继续启动 FastAPI 页面
        set "MONITORING_STATUS=disabled"
    ) else (
        popd
    )
) else (
    echo [1/3] 跳过 Prometheus 与 Grafana ...
)

echo.
echo [2/3] 设置 Grafana 入口环境变量 ...
set "GRAFANA_BASE_URL=http://127.0.0.1:3030"
set "GRAFANA_OVERVIEW_DASHBOARD_PATH=/d/langgraph-system-overview/langgraph-system-overview?orgId=1&refresh=10s&theme=light"

echo.
echo [3/3] 启动 FastAPI（前台）...
echo.
echo FastAPI:    http://127.0.0.1:8000
echo Metrics:    http://127.0.0.1:8000/metrics
if /i "%MONITORING_STATUS%"=="enabled" (
    echo Grafana:    http://127.0.0.1:3030
    echo Prometheus: http://127.0.0.1:9091
    echo Dashboard:  http://127.0.0.1:3030/d/langgraph-system-overview/langgraph-system-overview?orgId=1^&refresh=10s^&theme=light
) else (
    echo Grafana:    unavailable - Docker or monitoring containers are not running
    echo Prometheus: unavailable - Docker or monitoring containers are not running
)
echo.
echo 按 Ctrl+C 可停止 FastAPI；若监控容器已启动，它们会继续运行。
echo.
powershell -NoProfile -Command "try { $listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction Stop | Select-Object -First 1; if ($listener) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 (
    echo [提示] 检测到 8000 端口已有服务在运行，页面可能已经打开在 http://127.0.0.1:8000
    echo [提示] 如需重启，请先结束已有的 Python 或 uvicorn 进程后再运行本脚本
    goto :done
)

"%PYTHON_EXE%" -m uvicorn src.app.api:app --host 0.0.0.0 --port 8000

:done

endlocal
exit /b 0

:ensure_image
setlocal
set "TARGET_IMAGE=%~1"

docker image inspect "%TARGET_IMAGE%" >nul 2>&1
if not errorlevel 1 (
    echo [镜像] 已存在: %TARGET_IMAGE%
    endlocal & exit /b 0
)

echo [镜像] 本地缺失，开始尝试国内镜像源: %TARGET_IMAGE%
call :try_pull "%TARGET_IMAGE%" "docker.m.daocloud.io"
if not errorlevel 1 endlocal & exit /b 0
call :try_pull "%TARGET_IMAGE%" "hub-mirror.c.163.com"
if not errorlevel 1 endlocal & exit /b 0
call :try_pull "%TARGET_IMAGE%" "mirror.ccs.tencentyun.com"
if not errorlevel 1 endlocal & exit /b 0

echo [镜像] 国内镜像源预拉失败: %TARGET_IMAGE%
endlocal & exit /b 1

:try_pull
setlocal
set "TARGET_IMAGE=%~1"
set "MIRROR_HOST=%~2"
set "MIRROR_IMAGE=%MIRROR_HOST%/%TARGET_IMAGE%"

echo [镜像] 尝试 %MIRROR_IMAGE%
docker pull "%MIRROR_IMAGE%"
if errorlevel 1 (
    echo [镜像] 拉取失败: %MIRROR_IMAGE%
    endlocal & exit /b 1
)

docker tag "%MIRROR_IMAGE%" "%TARGET_IMAGE%"
if errorlevel 1 (
    echo [镜像] 回标失败: %TARGET_IMAGE%
    endlocal & exit /b 1
)

echo [镜像] 预拉成功并已回标: %TARGET_IMAGE%
endlocal & exit /b 0
