"""
存储后端 - 统一同步接口

实现 Redis（缓存层）与 MySQL（持久层）的双写同步：
  - 写操作：先写 MySQL 持久层，成功后同步写入 Redis 缓存层
  - 读操作：优先读 Redis 缓存，缓存未命中时回源 MySQL 并回填缓存
  - 删除操作：同时删除双端数据
  - 降级策略：Redis 不可用时自动降级为 MySQL 直读，不影响业务

架构对应开题报告中的"基础支撑层：存储与工具层"。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from src.storage.mysql_backend import MySQLMemoryBackend
from src.storage.redis_backend import RedisMemoryBackend
from src.monitoring import mark_storage_backend, observe_storage_operation

logger = logging.getLogger(__name__)


class SyncStorageBackend:
    """Redis-MySQL 双层同步存储后端

    写入策略（Write-Through）：
        MySQL 写入成功 → Redis 同步写入（失败仅告警，不回滚）

    读取策略（Cache-Aside）：
        Redis 命中 → 直接返回
        Redis 未命中 → 查询 MySQL → 回填 Redis → 返回
    """

    def __init__(
        self,
        mysql: Optional[MySQLMemoryBackend] = None,
        redis: Optional[RedisMemoryBackend] = None,
    ):
        self._mysql = mysql or MySQLMemoryBackend()
        self._redis = redis or RedisMemoryBackend()
        self._mysql_available = self._mysql.ping()
        self._redis_available = self._check_redis()
        mark_storage_backend("mysql", self._mysql_available)
        mark_storage_backend("redis", self._redis_available)
        if not self._mysql_available:
            logger.error(
                "MySQL 持久层不可用！数据将无法持久化。请检查 MySQL 服务是否启动。"
            )
        if not self._mysql_available and not self._redis_available:
            logger.error("MySQL 和 Redis 均不可用，存储层完全不可用！")

    def _check_redis(self) -> bool:
        """检测 Redis 是否可用"""
        try:
            with observe_storage_operation("redis", "ping"):
                result = self._redis.ping()
            mark_storage_backend("redis", result)
            return result
        except Exception:
            logger.warning("Redis 不可用，将降级为 MySQL 直读模式")
            mark_storage_backend("redis", False)
            return False

    # ================================================================
    #  会话管理
    # ================================================================

    def create_session(self, session_id: str, meta: Optional[Dict] = None) -> bool:
        """创建会话：先持久化到 MySQL，再缓存到 Redis"""
        ok = self._mysql.create_session(session_id, meta)
        if ok and self._redis_available:
            try:
                self._redis.save_session_meta(
                    session_id, {"session_id": session_id, "meta": meta or {}}
                )
            except Exception as e:
                logger.warning("Redis 同步 create_session 失败: %s", e)
        return ok

    def update_session_status(self, session_id: str, status: str) -> bool:
        """更新会话状态"""
        ok = self._mysql.update_session_status(session_id, status)
        if ok and self._redis_available:
            try:
                existing = self._redis.get_session_meta(session_id)
                if existing:
                    existing["status"] = status
                    self._redis.save_session_meta(session_id, existing)
            except Exception as e:
                logger.warning("Redis 同步 update_session_status 失败: %s", e)
        return ok

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """获取会话信息：缓存优先"""
        if self._redis_available:
            try:
                cached = self._redis.get_session_meta(session_id)
                if cached is not None:
                    return cached
            except Exception:
                pass
        result = self._mysql.get_session(session_id)
        # 回填缓存
        if result and self._redis_available:
            try:
                self._redis.save_session_meta(session_id, result)
            except Exception:
                pass
        return result

    def list_sessions(self) -> List[Dict[str, Any]]:
        """列出所有会话（始终从 MySQL 获取完整列表）"""
        return self._mysql.list_sessions()

    # ================================================================
    #  记忆条目 CRUD
    # ================================================================

    def put_entry(
        self,
        session_id: str,
        entry_id: str,
        data: Dict[str, Any],
        agent_name: str = "",
        entry_type: str = "state",
        data_hash: str = "",
    ) -> bool:
        """写入单条记忆：MySQL 先写，Redis 同步"""
        ok = self._mysql.put_entry(
            session_id, entry_id, data,
            agent_name=agent_name,
            entry_type=entry_type,
            data_hash=data_hash,
        )
        if ok and self._redis_available:
            try:
                cache_data = {
                    "entry_id": entry_id,
                    "agent_name": agent_name,
                    "entry_type": entry_type,
                    "data": data,
                    "data_hash": data_hash,
                }
                self._redis.put_entry(session_id, entry_id, cache_data)
            except Exception as e:
                logger.warning("Redis 同步 put_entry 失败: %s", e)
        return ok

    def put_batch(
        self,
        session_id: str,
        entries: List[Dict[str, Any]],
    ) -> int:
        """批量写入：MySQL 先写，Redis 逐条同步"""
        count = self._mysql.put_batch(session_id, entries)
        if count > 0 and self._redis_available:
            try:
                cache_entries = {}
                for e in entries[:count]:
                    eid = e["entry_id"]
                    cache_entries[eid] = {
                        "entry_id": eid,
                        "agent_name": e.get("agent_name", ""),
                        "entry_type": e.get("entry_type", "state"),
                        "data": e["data"],
                        "data_hash": e.get("data_hash", ""),
                    }
                self._redis.put_batch(session_id, cache_entries)
            except Exception as e:
                logger.warning("Redis 同步 put_batch 失败: %s", e)
        return count

    def get_entry(self, session_id: str, entry_id: str) -> Optional[Dict[str, Any]]:
        """读取单条记忆：缓存优先，未命中回源 MySQL"""
        if self._redis_available:
            try:
                cached = self._redis.get_entry(session_id, entry_id)
                if cached is not None:
                    logger.debug("缓存命中: %s/%s", session_id, entry_id)
                    return cached
            except Exception:
                pass

        result = self._mysql.get_entry(session_id, entry_id)
        # 回填缓存
        if result and self._redis_available:
            try:
                self._redis.put_entry(session_id, entry_id, result)
            except Exception:
                pass
        return result

    def get_all_entries(self, session_id: str) -> List[Dict[str, Any]]:
        """获取会话所有记忆（从 MySQL 获取保证完整性）"""
        return self._mysql.get_all_entries(session_id)

    def count_entries(self, session_id: str) -> int:
        """获取记忆条目总数"""
        # 优先用 Redis 快速计数
        if self._redis_available:
            try:
                count = self._redis.count_entries(session_id)
                if count > 0:
                    return count
            except Exception:
                pass
        return self._mysql.count_entries(session_id)

    def delete_entry(self, session_id: str, entry_id: str) -> bool:
        """删除单条记忆：双端同时删除"""
        ok = self._mysql.delete_entry(session_id, entry_id)
        if self._redis_available:
            try:
                self._redis.delete_entry(session_id, entry_id)
            except Exception as e:
                logger.warning("Redis 同步 delete_entry 失败: %s", e)
        return ok

    def delete_session(self, session_id: str) -> bool:
        """删除整个会话：双端同时删除"""
        ok = self._mysql.delete_session(session_id)
        if self._redis_available:
            try:
                self._redis.delete_session(session_id)
            except Exception as e:
                logger.warning("Redis 同步 delete_session 失败: %s", e)
        return ok

    # ================================================================
    #  篡改事件（仅持久层）
    # ================================================================

    def log_tamper_event(
        self,
        event_id: str,
        session_id: str,
        entry_id: str,
        scenario_type: str,
        expected_hash: str,
        actual_hash: str,
        severity: str = "critical",
        context: Optional[Dict] = None,
    ) -> bool:
        """记录篡改事件到 MySQL（安全审计数据不走缓存）"""
        return self._mysql.log_tamper_event(
            event_id, session_id, entry_id,
            scenario_type, expected_hash, actual_hash,
            severity, context,
        )

    def get_tamper_events(
        self, session_id: Optional[str] = None, scenario_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        return self._mysql.get_tamper_events(session_id, scenario_type)

    # ================================================================
    #  工具调用记录（仅持久层）
    # ================================================================

    def log_tool_call(
        self,
        session_id: str,
        agent_name: str,
        tool_name: str,
        input_data: Dict[str, Any],
        output_data: Dict[str, Any],
        duration_ms: float = 0,
    ) -> bool:
        return self._mysql.log_tool_call(
            session_id, agent_name, tool_name, input_data, output_data, duration_ms
        )

    def get_tool_calls(self, session_id: str) -> List[Dict[str, Any]]:
        return self._mysql.get_tool_calls(session_id)

    # ================================================================
    #  统计与运维
    # ================================================================

    def get_stats(self) -> Dict[str, Any]:
        """获取全局统计（从 MySQL 获取）"""
        stats = self._mysql.get_stats()
        stats["redis_available"] = self._redis_available
        return stats

    def warm_cache(self, session_id: str) -> int:
        """预热缓存：将 MySQL 中指定会话的数据加载到 Redis

        Returns:
            成功回填到缓存的条目数
        """
        if not self._redis_available:
            return 0
        entries = self._mysql.get_all_entries(session_id)
        loaded = 0
        for entry in entries:
            try:
                self._redis.put_entry(session_id, entry["entry_id"], entry)
                loaded += 1
            except Exception:
                pass
        # 缓存会话元数据
        session = self._mysql.get_session(session_id)
        if session:
            try:
                self._redis.save_session_meta(session_id, session)
            except Exception:
                pass
        return loaded

    # ================================================================
    #  业务数据 CRUD（运维会话 / 日志 / 诊断 / 修复）
    #
    #  数据流：MySQL（持久化）→ Redis（缓存）→ Agent / UI
    # ================================================================

    # ---- 运维会话 ----

    def save_ops_session(self, session_id: str, data: Dict[str, Any]) -> bool:
        """保存运维会话：MySQL 先写，Redis 同步"""
        with observe_storage_operation("mysql", "write_ops_session"):
            ok = self._mysql.save_ops_session(session_id, data)
        if ok and self._redis_available:
            try:
                with observe_storage_operation("redis", "write_ops_session"):
                    self._redis.save_ops_data("session", session_id, data)
                    self._redis.invalidate_ops_sessions_list()
            except Exception as e:
                logger.warning("Redis 同步 save_ops_session 失败: %s", e)
        return ok

    def load_ops_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """加载运维会话：Redis 优先，未命中回源 MySQL"""
        if self._redis_available:
            try:
                with observe_storage_operation("redis", "read_ops_session"):
                    cached = self._redis.load_ops_data("session", session_id)
                if cached is not None:
                    return cached
            except Exception:
                pass
        with observe_storage_operation("mysql", "read_ops_session"):
            result = self._mysql.load_ops_session(session_id)
        if result and self._redis_available:
            try:
                with observe_storage_operation("redis", "write_ops_session"):
                    self._redis.save_ops_data("session", session_id, result)
            except Exception:
                pass
        return result

    def list_ops_sessions(self) -> List[Dict[str, Any]]:
        """列出所有运维会话：尝试 Redis 缓存，否则查 MySQL"""
        if self._redis_available:
            try:
                with observe_storage_operation("redis", "list_ops_sessions"):
                    cached = self._redis.load_ops_sessions_list()
                if cached is not None:
                    return cached
            except Exception:
                pass
        with observe_storage_operation("mysql", "list_ops_sessions"):
            result = self._mysql.list_ops_sessions()
        if result and self._redis_available:
            try:
                with observe_storage_operation("redis", "write_ops_sessions_list"):
                    self._redis.save_ops_sessions_list(result)
            except Exception:
                pass
        return result

    def delete_ops_session(self, session_id: str) -> bool:
        """删除运维会话：双端同时删除"""
        with observe_storage_operation("mysql", "delete_ops_session"):
            ok = self._mysql.delete_ops_session(session_id)
        if self._redis_available:
            try:
                with observe_storage_operation("redis", "delete_ops_session"):
                    self._redis.delete_ops_data(session_id)
                    self._redis.invalidate_ops_sessions_list()
            except Exception as e:
                logger.warning("Redis 同步 delete_ops_session 失败: %s", e)
        return ok

    # ---- 运维日志 ----

    def save_ops_logs(self, session_id: str, data: Dict[str, Any]) -> bool:
        with observe_storage_operation("mysql", "write_ops_logs"):
            ok = self._mysql.save_ops_logs(session_id, data)
        if ok and self._redis_available:
            try:
                with observe_storage_operation("redis", "write_ops_logs"):
                    self._redis.save_ops_data("logs", session_id, data)
            except Exception as e:
                logger.warning("Redis 同步 save_ops_logs 失败: %s", e)
        return ok

    def load_ops_logs(self, session_id: str) -> Optional[Dict[str, Any]]:
        if self._redis_available:
            try:
                with observe_storage_operation("redis", "read_ops_logs"):
                    cached = self._redis.load_ops_data("logs", session_id)
                if cached is not None:
                    return cached
            except Exception:
                pass
        with observe_storage_operation("mysql", "read_ops_logs"):
            result = self._mysql.load_ops_logs(session_id)
        if result and self._redis_available:
            try:
                with observe_storage_operation("redis", "write_ops_logs"):
                    self._redis.save_ops_data("logs", session_id, result)
            except Exception:
                pass
        return result

    # ---- 运维诊断 ----

    def save_ops_diagnosis(self, session_id: str, data: Dict[str, Any]) -> bool:
        with observe_storage_operation("mysql", "write_ops_diagnosis"):
            ok = self._mysql.save_ops_diagnosis(session_id, data)
        if ok and self._redis_available:
            try:
                with observe_storage_operation("redis", "write_ops_diagnosis"):
                    self._redis.save_ops_data("diagnosis", session_id, data)
            except Exception as e:
                logger.warning("Redis 同步 save_ops_diagnosis 失败: %s", e)
        return ok

    def load_ops_diagnosis(self, session_id: str) -> Optional[Dict[str, Any]]:
        if self._redis_available:
            try:
                with observe_storage_operation("redis", "read_ops_diagnosis"):
                    cached = self._redis.load_ops_data("diagnosis", session_id)
                if cached is not None:
                    return cached
            except Exception:
                pass
        with observe_storage_operation("mysql", "read_ops_diagnosis"):
            result = self._mysql.load_ops_diagnosis(session_id)
        if result and self._redis_available:
            try:
                with observe_storage_operation("redis", "write_ops_diagnosis"):
                    self._redis.save_ops_data("diagnosis", session_id, result)
            except Exception:
                pass
        return result

    # ---- 运维修复 ----

    def save_ops_repair(self, session_id: str, data: Dict[str, Any]) -> bool:
        with observe_storage_operation("mysql", "write_ops_repair"):
            ok = self._mysql.save_ops_repair(session_id, data)
        if ok and self._redis_available:
            try:
                with observe_storage_operation("redis", "write_ops_repair"):
                    self._redis.save_ops_data("repair", session_id, data)
            except Exception as e:
                logger.warning("Redis 同步 save_ops_repair 失败: %s", e)
        return ok

    def load_ops_repair(self, session_id: str) -> Optional[Dict[str, Any]]:
        if self._redis_available:
            try:
                with observe_storage_operation("redis", "read_ops_repair"):
                    cached = self._redis.load_ops_data("repair", session_id)
                if cached is not None:
                    return cached
            except Exception:
                pass
        with observe_storage_operation("mysql", "read_ops_repair"):
            result = self._mysql.load_ops_repair(session_id)
        if result and self._redis_available:
            try:
                with observe_storage_operation("redis", "write_ops_repair"):
                    self._redis.save_ops_data("repair", session_id, result)
            except Exception:
                pass
        return result

    # ---- 业务数据缓存预热 ----

    def warm_ops_cache(self, session_id: str) -> int:
        """预热运维业务数据缓存"""
        if not self._redis_available:
            return 0
        loaded = 0
        for loader, dtype in [
            (self._mysql.load_ops_session, "session"),
            (self._mysql.load_ops_logs, "logs"),
            (self._mysql.load_ops_diagnosis, "diagnosis"),
            (self._mysql.load_ops_repair, "repair"),
        ]:
            try:
                data = loader(session_id)
                if data:
                    self._redis.save_ops_data(dtype, session_id, data)
                    loaded += 1
            except Exception:
                pass
        logger.info("缓存预热完成: session=%s, entries=%d", session_id, loaded)
        return loaded

    def close(self) -> None:
        """关闭所有连接"""
        self._mysql.close()

