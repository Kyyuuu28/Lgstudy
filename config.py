"""
项目配置文件
"""
import os
from pathlib import Path

# 项目根目录
PROJECT_ROOT = Path(__file__).parent

LOG_DIR = PROJECT_ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)

# 存储配置
SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", str(PROJECT_ROOT / "data" / "memory_store.db"))

# Redis配置 —— 生产环境务必通过环境变量注入
REDIS_HOST = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))
REDIS_DB = int(os.environ.get("REDIS_DB", "0"))
REDIS_PASSWORD = os.environ.get("REDIS_PASSWORD", "")

# MySQL配置（持久层）—— 生产环境务必通过环境变量注入
MYSQL_HOST = os.environ.get("MYSQL_HOST", "139.9.179.161")
MYSQL_PORT = int(os.environ.get("MYSQL_PORT", "3306"))
MYSQL_USER = os.environ.get("MYSQL_USER", "root")
MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", "mysql123")
MYSQL_DATABASE = os.environ.get("MYSQL_DATABASE", "Lang")

# 监控配置
GRAFANA_BASE_URL = os.getenv("GRAFANA_BASE_URL", "http://127.0.0.1:3030")
GRAFANA_OVERVIEW_DASHBOARD_PATH = os.getenv(
	"GRAFANA_OVERVIEW_DASHBOARD_PATH",
	"/d/langgraph-system-overview/langgraph-system-overview?orgId=1&refresh=10s&theme=light",
)

# 创建必要的目录
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
