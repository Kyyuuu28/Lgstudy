# Prometheus + Grafana + FastAPI 联调

## 一键启动

在仓库根目录运行：

```bat
start_observability_stack.bat
```

这个脚本会执行两件事：

1. 用 docker compose 启动 Prometheus 和 Grafana
2. 用本地 venv 的 Python 启动 FastAPI

如果 Docker Desktop 没启动，脚本会自动降级为“只启动 FastAPI”，这时首页和 /metrics 仍然可以打开，只是 3030 和 9091 不会可用。

如果 8000 端口已经有一个 FastAPI 实例在运行，脚本会直接提示“页面可能已经打开”，不会重复启动第二个实例。

## 手动启动命令

如果你想分开控制，可以按下面顺序运行。

### 1. 启动监控容器

```powershell
Set-Location "d:\Langgraph Study\external\spring-petclinic-microservices"
docker compose up -d prometheus-server grafana-server
```

### 2. 启动 FastAPI

```powershell
Set-Location "d:\Langgraph Study"
$env:GRAFANA_BASE_URL = "http://127.0.0.1:3030"
$env:GRAFANA_OVERVIEW_DASHBOARD_PATH = "/d/langgraph-system-overview/langgraph-system-overview?orgId=1&refresh=5s"
.\venv\Scripts\python.exe -m uvicorn src.app.api:app --host 0.0.0.0 --port 8000 --reload
```

如果你只是做联调验证，建议先不要带 --reload，避免在 Windows 环境里触发端口权限问题：

```powershell
Set-Location "d:\Langgraph Study"
$env:GRAFANA_BASE_URL = "http://127.0.0.1:3030"
$env:GRAFANA_OVERVIEW_DASHBOARD_PATH = "/d/langgraph-system-overview/langgraph-system-overview?orgId=1&refresh=5s"
.\venv\Scripts\python.exe -m uvicorn src.app.api:app --host 0.0.0.0 --port 8000
```

## 访问地址

- FastAPI 首页: http://127.0.0.1:8000
- Prometheus 指标: http://127.0.0.1:8000/metrics
- Grafana: http://127.0.0.1:3030
- Prometheus: http://127.0.0.1:9091
- Grafana Dashboard: http://127.0.0.1:3030/d/langgraph-system-overview/langgraph-system-overview?orgId=1&refresh=5s

## 停止命令

停止 FastAPI：当前终端按 Ctrl+C。

停止监控容器：

```powershell
Set-Location "d:\Langgraph Study\external\spring-petclinic-microservices"
docker compose stop prometheus-server grafana-server
```

如果需要彻底移除容器：

```powershell
Set-Location "d:\Langgraph Study\external\spring-petclinic-microservices"
docker compose rm -f prometheus-server grafana-server
```

## 联调检查

启动后，按下面顺序检查：

```powershell
Invoke-WebRequest http://127.0.0.1:8000/metrics | Select-Object -ExpandProperty StatusCode
Invoke-WebRequest http://127.0.0.1:9091/-/ready | Select-Object -ExpandProperty StatusCode
Invoke-WebRequest http://127.0.0.1:3030/api/health | Select-Object -ExpandProperty StatusCode
```

三个请求都返回 200，说明联调链路已经通了。

如果 Grafana 或 Prometheus 没起来，但 http://127.0.0.1:8000 能打开，说明当前处于 FastAPI 单机模式，通常是 Docker Desktop 未启动或监控容器启动失败。
