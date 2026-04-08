"""
应用层 - 统一数据存储后端

通过 SyncStorageBackend 实现 MySQL（持久层）+ Redis（缓存层）双写同步。
所有读写操作走 MySQL → Redis 数据流。

数据流：
  生成数据（离线） → JSON 文件（标准数据集） → 导入脚本
  → MySQL（持久化） → Redis（缓存） → Agent 系统运行 / UI 展示
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from src.storage import SyncStorageBackend

logger = logging.getLogger(__name__)

# 全局存储后端实例（延迟初始化）
_backend: Optional[SyncStorageBackend] = None


def _get_backend() -> SyncStorageBackend:
    """获取全局 SyncStorageBackend 实例（单例）"""
    global _backend
    if _backend is None:
        _backend = SyncStorageBackend()
        logger.info("已初始化 SyncStorageBackend（MySQL + Redis 双层存储）")
    return _backend


# ------------------------------------------------------------------ #
#  会话管理
# ------------------------------------------------------------------ #

def save_session(session_id: str, data: Dict[str, Any]) -> bool:
    """保存工作流会话 → MySQL 持久化 + Redis 缓存"""
    data["session_id"] = session_id
    return _get_backend().save_ops_session(session_id, data)


def load_session(session_id: str) -> Optional[Dict[str, Any]]:
    """加载工作流会话 ← Redis 缓存优先，未命中回源 MySQL"""
    return _get_backend().load_ops_session(session_id)


def list_sessions() -> List[Dict[str, Any]]:
    """列出所有会话（按时间倒序）"""
    return _get_backend().list_ops_sessions()


def delete_session(session_id: str) -> bool:
    """删除会话及关联数据（MySQL + Redis 双端删除）"""
    return _get_backend().delete_ops_session(session_id)


# ------------------------------------------------------------------ #
#  日志存储
# ------------------------------------------------------------------ #

def save_logs(session_id: str, data: Dict[str, Any]) -> bool:
    """保存采集到的日志 → MySQL + Redis"""
    return _get_backend().save_ops_logs(session_id, data)


def load_logs(session_id: str) -> Optional[Dict[str, Any]]:
    """加载日志 ← Redis 优先，未命中回源 MySQL"""
    return _get_backend().load_ops_logs(session_id)


# ------------------------------------------------------------------ #
#  诊断结果存储
# ------------------------------------------------------------------ #

def save_diagnosis(session_id: str, data: Dict[str, Any]) -> bool:
    """保存诊断结果 → MySQL + Redis"""
    return _get_backend().save_ops_diagnosis(session_id, data)


def load_diagnosis(session_id: str) -> Optional[Dict[str, Any]]:
    """加载诊断结果 ← Redis 优先，未命中回源 MySQL"""
    return _get_backend().load_ops_diagnosis(session_id)


# ------------------------------------------------------------------ #
#  修复建议存储
# ------------------------------------------------------------------ #

def save_repair(session_id: str, data: Dict[str, Any]) -> bool:
    """保存修复建议 → MySQL + Redis"""
    return _get_backend().save_ops_repair(session_id, data)


def load_repair(session_id: str) -> Optional[Dict[str, Any]]:
    """加载修复建议 ← Redis 优先，未命中回源 MySQL"""
    return _get_backend().load_ops_repair(session_id)
