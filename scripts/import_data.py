"""
数据导入脚本

将标准 JSON 数据集导入 MySQL（持久层），并预热 Redis 缓存。

数据流：
  JSON 文件（标准数据集）→ 本脚本 → MySQL（持久化）→ Redis（缓存）

支持两种数据源：
  1. 离线生成的标准数据集：data/dataset/
  2. 旧版文件存储的数据：data/ops_store/

用法：
  python scripts/import_data.py [--source data/dataset] [--warm-cache]
  python scripts/import_data.py --source data/ops_store --warm-cache
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, Optional

# 确保项目根目录在 sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.storage import SyncStorageBackend

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    """安全读取 JSON 文件"""
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        logger.error("读取文件失败 %s: %s", path, e)
        return None


def import_dataset(source_dir: Path, backend: SyncStorageBackend, warm_cache: bool) -> Dict[str, int]:
    """将 JSON 数据集导入 MySQL + Redis

    Args:
        source_dir: JSON 数据集根目录（含 sessions/, logs/, diagnoses/, repairs/ 子目录）
        backend: SyncStorageBackend 实例
        warm_cache: 是否在导入后预热 Redis 缓存

    Returns:
        各类型导入数量统计
    """
    stats = {"sessions": 0, "logs": 0, "diagnoses": 0, "repairs": 0, "errors": 0, "cache_warmed": 0}

    sessions_dir = source_dir / "sessions"
    logs_dir = source_dir / "logs"
    diagnoses_dir = source_dir / "diagnoses"
    repairs_dir = source_dir / "repairs"

    if not sessions_dir.exists():
        logger.error("未找到会话目录: %s", sessions_dir)
        return stats

    # 收集所有 session_id
    session_files = sorted(sessions_dir.glob("*.json"))
    total = len(session_files)

    if total == 0:
        logger.warning("数据集为空，未找到 JSON 文件")
        return stats

    logger.info("发现 %d 个会话文件，开始导入...", total)

    for idx, session_file in enumerate(session_files, 1):
        session_id = session_file.stem
        logger.info("[%d/%d] 导入会话 %s", idx, total, session_id)

        # 1. 导入会话
        session_data = _read_json(session_file)
        if session_data:
            try:
                if backend.save_ops_session(session_id, session_data):
                    stats["sessions"] += 1
                else:
                    logger.warning("  会话写入失败: %s", session_id)
                    stats["errors"] += 1
            except Exception as e:
                logger.error("  会话导入异常 %s: %s", session_id, e)
                stats["errors"] += 1

        # 2. 导入日志
        log_file = logs_dir / f"{session_id}.json"
        log_data = _read_json(log_file)
        if log_data:
            try:
                if backend.save_ops_logs(session_id, log_data):
                    stats["logs"] += 1
            except Exception as e:
                logger.error("  日志导入异常 %s: %s", session_id, e)
                stats["errors"] += 1

        # 3. 导入诊断
        diag_file = diagnoses_dir / f"{session_id}.json"
        diag_data = _read_json(diag_file)
        if diag_data:
            try:
                if backend.save_ops_diagnosis(session_id, diag_data):
                    stats["diagnoses"] += 1
            except Exception as e:
                logger.error("  诊断导入异常 %s: %s", session_id, e)
                stats["errors"] += 1

        # 4. 导入修复
        repair_file = repairs_dir / f"{session_id}.json"
        repair_data = _read_json(repair_file)
        if repair_data:
            try:
                if backend.save_ops_repair(session_id, repair_data):
                    stats["repairs"] += 1
            except Exception as e:
                logger.error("  修复导入异常 %s: %s", session_id, e)
                stats["errors"] += 1

        # 5. 预热缓存
        if warm_cache:
            try:
                loaded = backend.warm_ops_cache(session_id)
                stats["cache_warmed"] += loaded
            except Exception as e:
                logger.warning("  缓存预热失败 %s: %s", session_id, e)

    return stats


def main():
    parser = argparse.ArgumentParser(description="将 JSON 数据集导入 MySQL + Redis")
    parser.add_argument(
        "--source",
        type=str,
        default=str(PROJECT_ROOT / "data" / "dataset"),
        help="JSON 数据集目录（默认 data/dataset）",
    )
    parser.add_argument(
        "--warm-cache",
        action="store_true",
        default=False,
        help="导入后预热 Redis 缓存",
    )
    args = parser.parse_args()

    source_dir = Path(args.source)
    if not source_dir.exists():
        print(f"❌ 数据源目录不存在: {source_dir}")
        sys.exit(1)

    print(f"📥 开始导入数据: {source_dir}")
    print(f"   预热缓存: {'是' if args.warm_cache else '否'}")
    print()

    # 初始化存储后端
    try:
        backend = SyncStorageBackend()
        print("✅ MySQL + Redis 存储后端初始化成功")
    except Exception as e:
        print(f"❌ 存储后端初始化失败: {e}")
        sys.exit(1)

    # 执行导入
    stats = import_dataset(source_dir, backend, args.warm_cache)

    # 输出结果
    print()
    print("=" * 50)
    print("📊 导入结果统计")
    print("=" * 50)
    print(f"  会话 (sessions):   {stats['sessions']} 条")
    print(f"  日志 (logs):       {stats['logs']} 条")
    print(f"  诊断 (diagnoses):  {stats['diagnoses']} 条")
    print(f"  修复 (repairs):    {stats['repairs']} 条")
    print(f"  缓存预热:          {stats['cache_warmed']} 项")
    print(f"  错误:              {stats['errors']} 个")
    print("=" * 50)

    if stats["errors"] > 0:
        print("⚠️  部分数据导入失败，请检查日志")
    else:
        print("✅ 所有数据导入成功！")


if __name__ == "__main__":
    main()
