"""
项目配置文件
"""
import os
from pathlib import Path

# 项目根目录
PROJECT_ROOT = Path(__file__).parent

# 日志配置
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_DIR = PROJECT_ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)

# 存储配置
SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", str(PROJECT_ROOT / "data" / "memory_store.db"))
TAMPER_LOG_PATH = os.getenv("TAMPER_LOG_PATH", str(LOG_DIR / "tamper_log.jsonl"))

# Redis配置
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
REDIS_DB = int(os.getenv("REDIS_DB", 0))

# 防篡改配置
ENABLE_TAMPERING_PROTECTION = os.getenv("ENABLE_TAMPERING_PROTECTION", "true").lower() == "true"
HASH_ALGORITHM = "sha256"

# 日志格式
LOG_FORMAT = "[%(asctime)s] %(name)s - %(levelname)s - %(message)s"

# 创建必要的目录
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
