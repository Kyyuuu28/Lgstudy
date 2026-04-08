"""
存储后端 - Redis 实现

提供基于 Redis 的记忆条目存储，支持：
  - 会话级隔离（按 session_id 前缀）
  - 记忆条目的CRUD
  - 过期策略（TTL）
  - 批量读写
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

import redis

from config import REDIS_HOST, REDIS_PORT, REDIS_DB, REDIS_PASSWORD

logger = logging.getLogger(__name__)


class RedisMemoryBackend:
    """Redis 记忆存储后端

    键结构：
      memory:{session_id}:{entry_id}  -> JSON 序列化的记忆条目
      session:{session_id}:meta       -> 会话元数据
      session:{session_id}:index      -> 记忆条目ID有序集合 (ZSET, score=timestamp)
    """

    def __init__(
        self,
        host: str = REDIS_HOST,
        port: int = REDIS_PORT,
        db: int = REDIS_DB,
        password: str = REDIS_PASSWORD,
        key_prefix: str = "langgraph",
        default_ttl: int = 86400 * 7,  # 默认7天
    ):
        self._pool = redis.ConnectionPool(
            host=host, port=port, db=db,
            password=password or None,
            decode_responses=True,
        )
        self._client = redis.Redis(connection_pool=self._pool)
        self._prefix = key_prefix
        self._default_ttl = default_ttl

    # ---- key helpers ----

    def _mem_key(self, session_id: str, entry_id: str) -> str:
        return f"{self._prefix}:memory:{session_id}:{entry_id}"

    def _index_key(self, session_id: str) -> str:
        return f"{self._prefix}:session:{session_id}:index"

    def _meta_key(self, session_id: str) -> str:
        return f"{self._prefix}:session:{session_id}:meta"

    # ---- 写入 ----

    def put_entry(
        self,
        session_id: str,
        entry_id: str,
        data: Dict[str, Any],
        ttl: Optional[int] = None,
    ) -> bool:
        """写入单条记忆条目"""
        try:
            pipe = self._client.pipeline()
            payload = json.dumps(data, ensure_ascii=False, default=str)
            key = self._mem_key(session_id, entry_id)
            pipe.set(key, payload, ex=ttl or self._default_ttl)
            pipe.zadd(
                self._index_key(session_id),
                {entry_id: time.time()},
            )
            pipe.execute()
            return True
        except redis.RedisError as e:
            logger.error("Redis put_entry failed: %s", e)
            return False

    def put_batch(
        self,
        session_id: str,
        entries: Dict[str, Dict[str, Any]],
        ttl: Optional[int] = None,
    ) -> int:
        """批量写入记忆条目，返回成功条数"""
        ok = 0
        pipe = self._client.pipeline()
        ts = time.time()
        try:
            for entry_id, data in entries.items():
                payload = json.dumps(data, ensure_ascii=False, default=str)
                key = self._mem_key(session_id, entry_id)
                pipe.set(key, payload, ex=ttl or self._default_ttl)
                pipe.zadd(self._index_key(session_id), {entry_id: ts})
                ok += 1
            pipe.execute()
            return ok
        except redis.RedisError as e:
            logger.error("Redis put_batch failed: %s", e)
            return 0

    # ---- 读取 ----

    def get_entry(self, session_id: str, entry_id: str) -> Optional[Dict[str, Any]]:
        """读取单条记忆条目"""
        try:
            raw = self._client.get(self._mem_key(session_id, entry_id))
            if raw is None:
                return None
            return json.loads(raw)
        except (redis.RedisError, json.JSONDecodeError) as e:
            logger.error("Redis get_entry failed: %s", e)
            return None

    def get_all_entries(
        self, session_id: str, limit: int = 0
    ) -> List[Dict[str, Any]]:
        """获取会话内所有记忆条目（按时间排序）"""
        try:
            ids = self._client.zrange(self._index_key(session_id), 0, -1)
            if limit > 0:
                ids = ids[:limit]
            results = []
            if ids:
                pipe = self._client.pipeline()
                for eid in ids:
                    pipe.get(self._mem_key(session_id, eid))
                raw_list = pipe.execute()
                for raw in raw_list:
                    if raw:
                        results.append(json.loads(raw))
            return results
        except (redis.RedisError, json.JSONDecodeError) as e:
            logger.error("Redis get_all_entries failed: %s", e)
            return []

    def count_entries(self, session_id: str) -> int:
        """获取会话记忆条目数"""
        try:
            return self._client.zcard(self._index_key(session_id))
        except redis.RedisError:
            return 0

    # ---- 会话元数据 ----

    def save_session_meta(self, session_id: str, meta: Dict[str, Any]) -> bool:
        try:
            payload = json.dumps(meta, ensure_ascii=False, default=str)
            self._client.set(self._meta_key(session_id), payload, ex=self._default_ttl)
            return True
        except redis.RedisError as e:
            logger.error("Redis save_session_meta failed: %s", e)
            return False

    def get_session_meta(self, session_id: str) -> Optional[Dict[str, Any]]:
        try:
            raw = self._client.get(self._meta_key(session_id))
            return json.loads(raw) if raw else None
        except (redis.RedisError, json.JSONDecodeError):
            return None

    def list_sessions(self) -> List[str]:
        """列出所有session ID"""
        try:
            pattern = f"{self._prefix}:session:*:meta"
            keys = self._client.keys(pattern)
            sessions = []
            for k in keys:
                parts = k.split(":")
                if len(parts) >= 3:
                    sessions.append(parts[2])
            return sessions
        except redis.RedisError:
            return []

    # ---- 删除 ----

    def delete_entry(self, session_id: str, entry_id: str) -> bool:
        try:
            pipe = self._client.pipeline()
            pipe.delete(self._mem_key(session_id, entry_id))
            pipe.zrem(self._index_key(session_id), entry_id)
            pipe.execute()
            return True
        except redis.RedisError:
            return False

    def delete_session(self, session_id: str) -> bool:
        """删除整个会话的所有数据"""
        try:
            ids = self._client.zrange(self._index_key(session_id), 0, -1)
            pipe = self._client.pipeline()
            for eid in ids:
                pipe.delete(self._mem_key(session_id, eid))
            pipe.delete(self._index_key(session_id))
            pipe.delete(self._meta_key(session_id))
            pipe.execute()
            return True
        except redis.RedisError:
            return False

    # ---- 工具 ----

    def ping(self) -> bool:
        try:
            return self._client.ping()
        except redis.RedisError:
            return False

    def flush_all(self) -> None:
        """清空当前前缀下的所有数据（慎用）"""
        pattern = f"{self._prefix}:*"
        keys = self._client.keys(pattern)
        if keys:
            self._client.delete(*keys)

    # ================================================================
    #  业务数据缓存 (ops_sessions / ops_logs / ops_diagnoses / ops_repairs)
    # ================================================================

    def _ops_key(self, data_type: str, session_id: str) -> str:
        return f"{self._prefix}:ops:{data_type}:{session_id}"

    def save_ops_data(self, data_type: str, session_id: str, data: Dict[str, Any]) -> bool:
        """缓存业务数据 (data_type: session/logs/diagnosis/repair)"""
        try:
            payload = json.dumps(data, ensure_ascii=False, default=str)
            self._client.set(
                self._ops_key(data_type, session_id),
                payload,
                ex=self._default_ttl,
            )
            return True
        except redis.RedisError as e:
            logger.error("Redis save_ops_data(%s) failed: %s", data_type, e)
            return False

    def load_ops_data(self, data_type: str, session_id: str) -> Optional[Dict[str, Any]]:
        """读取业务数据缓存"""
        try:
            raw = self._client.get(self._ops_key(data_type, session_id))
            if raw is None:
                return None
            return json.loads(raw)
        except (redis.RedisError, json.JSONDecodeError) as e:
            logger.error("Redis load_ops_data(%s) failed: %s", data_type, e)
            return None

    def delete_ops_data(self, session_id: str) -> bool:
        """删除指定会话的所有业务数据缓存"""
        try:
            pipe = self._client.pipeline()
            for dtype in ("session", "logs", "diagnosis", "repair"):
                pipe.delete(self._ops_key(dtype, session_id))
            pipe.execute()
            return True
        except redis.RedisError:
            return False

    def invalidate_ops_sessions_list(self) -> bool:
        """使会话列表缓存失效"""
        try:
            self._client.delete(f"{self._prefix}:ops:sessions_list")
            return True
        except redis.RedisError:
            return False

    def save_ops_sessions_list(self, sessions: list) -> bool:
        """缓存会话列表"""
        try:
            payload = json.dumps(sessions, ensure_ascii=False, default=str)
            self._client.set(
                f"{self._prefix}:ops:sessions_list",
                payload,
                ex=300,  # 列表缓存 5 分钟
            )
            return True
        except redis.RedisError:
            return False

    def load_ops_sessions_list(self) -> Optional[list]:
        """读取会话列表缓存"""
        try:
            raw = self._client.get(f"{self._prefix}:ops:sessions_list")
            if raw is None:
                return None
            return json.loads(raw)
        except (redis.RedisError, json.JSONDecodeError):
            return None
