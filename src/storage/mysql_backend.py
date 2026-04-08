"""
存储后端 - MySQL 实现（持久层）

提供基于 MySQL 的记忆条目持久化存储，支持：
  - 会话级隔离
  - 记忆条目 CRUD
  - 事务安全
  - 篡改事件审计表
  - 工具调用记录

替代原有 SQLite 后端，作为远程持久层与 Redis 缓存层配合使用。
"""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional

import pymysql
from dbutils.pooled_db import PooledDB

from config import MYSQL_HOST, MYSQL_PORT, MYSQL_USER, MYSQL_PASSWORD, MYSQL_DATABASE

logger = logging.getLogger(__name__)

_CREATE_TABLES_SQL = [
    """
    CREATE TABLE IF NOT EXISTS sessions (
        session_id   VARCHAR(128) PRIMARY KEY,
        status       VARCHAR(32)  NOT NULL DEFAULT 'pending',
        created_at   VARCHAR(64)  NOT NULL,
        updated_at   VARCHAR(64)  NOT NULL,
        meta_json    TEXT         NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS memory_entries (
        id           BIGINT AUTO_INCREMENT PRIMARY KEY,
        session_id   VARCHAR(128) NOT NULL,
        entry_id     VARCHAR(128) NOT NULL,
        agent_name   VARCHAR(128) NOT NULL DEFAULT '',
        entry_type   VARCHAR(64)  NOT NULL DEFAULT 'state',
        data_json    LONGTEXT     NOT NULL,
        data_hash    VARCHAR(128) NOT NULL DEFAULT '',
        created_at   VARCHAR(64)  NOT NULL,
        UNIQUE KEY uq_session_entry (session_id, entry_id),
        INDEX idx_mem_session (session_id),
        INDEX idx_mem_agent   (agent_name)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS tamper_events (
        id             BIGINT AUTO_INCREMENT PRIMARY KEY,
        event_id       VARCHAR(128) NOT NULL UNIQUE,
        session_id     VARCHAR(128) NOT NULL,
        entry_id       VARCHAR(128) NOT NULL DEFAULT '',
        scenario_type  VARCHAR(64)  NOT NULL DEFAULT '',
        expected_hash  VARCHAR(256) NOT NULL,
        actual_hash    VARCHAR(256) NOT NULL,
        severity       VARCHAR(32)  NOT NULL DEFAULT 'critical',
        detected_at    VARCHAR(64)  NOT NULL,
        context_json   TEXT         NOT NULL,
        INDEX idx_tamper_session (session_id),
        INDEX idx_tamper_type    (scenario_type)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS tool_calls (
        id           BIGINT AUTO_INCREMENT PRIMARY KEY,
        session_id   VARCHAR(128) NOT NULL,
        agent_name   VARCHAR(128) NOT NULL,
        tool_name    VARCHAR(128) NOT NULL,
        input_json   TEXT         NOT NULL,
        output_json  TEXT         NOT NULL,
        called_at    VARCHAR(64)  NOT NULL,
        duration_ms  DOUBLE       NOT NULL DEFAULT 0,
        INDEX idx_tool_session (session_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    # ---- 业务数据表（运维诊断数据流） ----
    """
    CREATE TABLE IF NOT EXISTS ops_sessions (
        session_id   VARCHAR(128) PRIMARY KEY,
        status       VARCHAR(32)  NOT NULL DEFAULT 'pending',
        created_at   VARCHAR(64)  NOT NULL,
        updated_at   VARCHAR(64)  NOT NULL,
        log_summary_json     LONGTEXT,
        diagnosis_result_json LONGTEXT,
        repair_suggestion_json LONGTEXT,
        messages_json        LONGTEXT,
        error_message        TEXT,
        extra_json           LONGTEXT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS ops_logs (
        id           BIGINT AUTO_INCREMENT PRIMARY KEY,
        session_id   VARCHAR(128) NOT NULL UNIQUE,
        raw_text     LONGTEXT,
        summary_json LONGTEXT     NOT NULL,
        collected_at VARCHAR(64)  NOT NULL,
        INDEX idx_ops_logs_session (session_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS ops_diagnoses (
        id           BIGINT AUTO_INCREMENT PRIMARY KEY,
        session_id   VARCHAR(128) NOT NULL UNIQUE,
        diagnosis_json LONGTEXT   NOT NULL,
        diagnosed_at VARCHAR(64)  NOT NULL,
        INDEX idx_ops_diag_session (session_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS ops_repairs (
        id           BIGINT AUTO_INCREMENT PRIMARY KEY,
        session_id   VARCHAR(128) NOT NULL UNIQUE,
        suggestion_json LONGTEXT  NOT NULL,
        generated_at VARCHAR(64)  NOT NULL,
        INDEX idx_ops_repair_session (session_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
]


class MySQLMemoryBackend:
    """MySQL 记忆存储后端（持久层）"""

    def __init__(
        self,
        host: str = MYSQL_HOST,
        port: int = MYSQL_PORT,
        user: str = MYSQL_USER,
        password: str = MYSQL_PASSWORD,
        database: str = MYSQL_DATABASE,
        max_connections: int = 10,
    ):
        self._pool = None
        self._available = False
        try:
            self._pool = PooledDB(
                creator=pymysql,
                maxconnections=max_connections,
                mincached=2,
                maxcached=5,
                blocking=True,
                host=host,
                port=port,
                user=user,
                password=password,
                database=database,
                charset="utf8mb4",
                cursorclass=pymysql.cursors.DictCursor,
                autocommit=False,
            )
            self._available = True
            self._init_tables()
        except Exception as e:
            self._available = False
            self._pool = None
            logger.error(
                "MySQL 连接失败（%s:%s），持久层不可用: %s", host, port, e
            )

    def ping(self) -> bool:
        """检测 MySQL 是否可用"""
        return self._available

    def _init_tables(self):
        """初始化表结构"""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            for sql in _CREATE_TABLES_SQL:
                cursor.execute(sql)
            conn.commit()

    @contextmanager
    def _get_conn(self):
        """从连接池获取连接的上下文管理器"""
        if not self._available or self._pool is None:
            raise pymysql.OperationalError(0, "MySQL 不可用")
        conn = self._pool.connection()
        try:
            yield conn
        finally:
            conn.close()

    # ---- 会话 ----

    def create_session(self, session_id: str, meta: Optional[Dict] = None) -> bool:
        now = datetime.now().isoformat()
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "REPLACE INTO sessions "
                    "(session_id, status, created_at, updated_at, meta_json) "
                    "VALUES (%s, 'pending', %s, %s, %s)",
                    (session_id, now, now, json.dumps(meta or {}, ensure_ascii=False)),
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL create_session: %s", e)
            return False

    def update_session_status(self, session_id: str, status: str) -> bool:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE sessions SET status=%s, updated_at=%s WHERE session_id=%s",
                    (status, datetime.now().isoformat(), session_id),
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL update_session_status: %s", e)
            return False

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM sessions WHERE session_id=%s", (session_id,)
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return {
                    "session_id": row["session_id"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "meta": json.loads(row["meta_json"]),
                }
        except (pymysql.Error, json.JSONDecodeError) as e:
            logger.error("MySQL get_session: %s", e)
            return None

    def list_sessions(self) -> List[Dict[str, Any]]:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM sessions ORDER BY updated_at DESC"
                )
                rows = cursor.fetchall()
                return [
                    {
                        "session_id": r["session_id"],
                        "status": r["status"],
                        "created_at": r["created_at"],
                        "updated_at": r["updated_at"],
                    }
                    for r in rows
                ]
        except pymysql.Error:
            return []

    # ---- 记忆条目 ----

    def put_entry(
        self,
        session_id: str,
        entry_id: str,
        data: Dict[str, Any],
        agent_name: str = "",
        entry_type: str = "state",
        data_hash: str = "",
    ) -> bool:
        now = datetime.now().isoformat()
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "REPLACE INTO memory_entries "
                    "(session_id, entry_id, agent_name, entry_type, data_json, data_hash, created_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (
                        session_id,
                        entry_id,
                        agent_name,
                        entry_type,
                        json.dumps(data, ensure_ascii=False, default=str),
                        data_hash,
                        now,
                    ),
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL put_entry: %s", e)
            return False

    def put_batch(
        self,
        session_id: str,
        entries: List[Dict[str, Any]],
    ) -> int:
        """批量写入，entries 每项需含 entry_id, data，可选 agent_name/entry_type/data_hash"""
        now = datetime.now().isoformat()
        ok = 0
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                for e in entries:
                    cursor.execute(
                        "REPLACE INTO memory_entries "
                        "(session_id, entry_id, agent_name, entry_type, data_json, data_hash, created_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        (
                            session_id,
                            e["entry_id"],
                            e.get("agent_name", ""),
                            e.get("entry_type", "state"),
                            json.dumps(e["data"], ensure_ascii=False, default=str),
                            e.get("data_hash", ""),
                            now,
                        ),
                    )
                    ok += 1
                conn.commit()
            return ok
        except pymysql.Error as e:
            logger.error("MySQL put_batch: %s", e)
            return ok

    def get_entry(self, session_id: str, entry_id: str) -> Optional[Dict[str, Any]]:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM memory_entries WHERE session_id=%s AND entry_id=%s",
                    (session_id, entry_id),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return {
                    "entry_id": row["entry_id"],
                    "agent_name": row["agent_name"],
                    "entry_type": row["entry_type"],
                    "data": json.loads(row["data_json"]),
                    "data_hash": row["data_hash"],
                    "created_at": row["created_at"],
                }
        except (pymysql.Error, json.JSONDecodeError) as e:
            logger.error("MySQL get_entry: %s", e)
            return None

    def get_all_entries(self, session_id: str) -> List[Dict[str, Any]]:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM memory_entries WHERE session_id=%s ORDER BY id",
                    (session_id,),
                )
                rows = cursor.fetchall()
                return [
                    {
                        "entry_id": r["entry_id"],
                        "agent_name": r["agent_name"],
                        "entry_type": r["entry_type"],
                        "data": json.loads(r["data_json"]),
                        "data_hash": r["data_hash"],
                        "created_at": r["created_at"],
                    }
                    for r in rows
                ]
        except (pymysql.Error, json.JSONDecodeError):
            return []

    def count_entries(self, session_id: str) -> int:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT COUNT(*) as cnt FROM memory_entries WHERE session_id=%s",
                    (session_id,),
                )
                row = cursor.fetchone()
                return row["cnt"] if row else 0
        except pymysql.Error:
            return 0

    # ---- 删除 ----

    def delete_entry(self, session_id: str, entry_id: str) -> bool:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "DELETE FROM memory_entries WHERE session_id=%s AND entry_id=%s",
                    (session_id, entry_id),
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL delete_entry: %s", e)
            return False

    def delete_session(self, session_id: str) -> bool:
        """删除整个会话及其所有数据"""
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "DELETE FROM memory_entries WHERE session_id=%s", (session_id,)
                )
                cursor.execute(
                    "DELETE FROM tool_calls WHERE session_id=%s", (session_id,)
                )
                cursor.execute(
                    "DELETE FROM tamper_events WHERE session_id=%s", (session_id,)
                )
                cursor.execute(
                    "DELETE FROM sessions WHERE session_id=%s", (session_id,)
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL delete_session: %s", e)
            return False

    # ---- 篡改事件 ----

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
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "REPLACE INTO tamper_events "
                    "(event_id, session_id, entry_id, scenario_type, "
                    "expected_hash, actual_hash, severity, detected_at, context_json) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        event_id,
                        session_id,
                        entry_id,
                        scenario_type,
                        expected_hash,
                        actual_hash,
                        severity,
                        datetime.now().isoformat(),
                        json.dumps(context or {}, ensure_ascii=False),
                    ),
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL log_tamper_event: %s", e)
            return False

    def get_tamper_events(
        self, session_id: Optional[str] = None, scenario_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                sql = "SELECT * FROM tamper_events WHERE 1=1"
                params: list = []
                if session_id:
                    sql += " AND session_id=%s"
                    params.append(session_id)
                if scenario_type:
                    sql += " AND scenario_type=%s"
                    params.append(scenario_type)
                sql += " ORDER BY detected_at"
                cursor.execute(sql, params)
                rows = cursor.fetchall()
                return [
                    {
                        "event_id": r["event_id"],
                        "session_id": r["session_id"],
                        "entry_id": r["entry_id"],
                        "scenario_type": r["scenario_type"],
                        "expected_hash": r["expected_hash"],
                        "actual_hash": r["actual_hash"],
                        "severity": r["severity"],
                        "detected_at": r["detected_at"],
                        "context": json.loads(r["context_json"]),
                    }
                    for r in rows
                ]
        except (pymysql.Error, json.JSONDecodeError):
            return []

    # ---- 工具调用记录 ----

    def log_tool_call(
        self,
        session_id: str,
        agent_name: str,
        tool_name: str,
        input_data: Dict[str, Any],
        output_data: Dict[str, Any],
        duration_ms: float = 0,
    ) -> bool:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO tool_calls "
                    "(session_id, agent_name, tool_name, input_json, output_json, called_at, duration_ms) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (
                        session_id,
                        agent_name,
                        tool_name,
                        json.dumps(input_data, ensure_ascii=False, default=str),
                        json.dumps(output_data, ensure_ascii=False, default=str),
                        datetime.now().isoformat(),
                        duration_ms,
                    ),
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL log_tool_call: %s", e)
            return False

    def get_tool_calls(self, session_id: str) -> List[Dict[str, Any]]:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM tool_calls WHERE session_id=%s ORDER BY called_at",
                    (session_id,),
                )
                rows = cursor.fetchall()
                return [
                    {
                        "session_id": r["session_id"],
                        "agent_name": r["agent_name"],
                        "tool_name": r["tool_name"],
                        "input": json.loads(r["input_json"]),
                        "output": json.loads(r["output_json"]),
                        "called_at": r["called_at"],
                        "duration_ms": r["duration_ms"],
                    }
                    for r in rows
                ]
        except (pymysql.Error, json.JSONDecodeError):
            return []

    # ---- 统计 ----

    def get_stats(self) -> Dict[str, Any]:
        """获取全局统计"""
        stats = {}
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) as cnt FROM sessions")
                stats["total_sessions"] = cursor.fetchone()["cnt"]
                cursor.execute("SELECT COUNT(*) as cnt FROM memory_entries")
                stats["total_entries"] = cursor.fetchone()["cnt"]
                cursor.execute("SELECT COUNT(*) as cnt FROM tamper_events")
                stats["total_tamper_events"] = cursor.fetchone()["cnt"]
                cursor.execute("SELECT COUNT(*) as cnt FROM tool_calls")
                stats["total_tool_calls"] = cursor.fetchone()["cnt"]
                cursor.execute(
                    "SELECT scenario_type, COUNT(*) as cnt "
                    "FROM tamper_events GROUP BY scenario_type"
                )
                rows = cursor.fetchall()
                stats["tamper_by_scenario"] = {
                    r["scenario_type"]: r["cnt"] for r in rows
                }
        except pymysql.Error:
            pass
        return stats

    def close(self) -> None:
        """关闭连接池"""
        if self._pool:
            self._pool.close()

    # ================================================================
    #  业务数据 - 运维会话 (ops_sessions)
    # ================================================================

    def save_ops_session(self, session_id: str, data: Dict[str, Any]) -> bool:
        """保存/更新运维会话（含完整业务数据）"""
        now = datetime.now().isoformat()
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                # 先查是否已存在，保留 created_at
                cursor.execute(
                    "SELECT created_at FROM ops_sessions WHERE session_id=%s",
                    (session_id,),
                )
                existing = cursor.fetchone()
                created_at = (
                    existing["created_at"]
                    if existing
                    else data.get("created_at", now)
                )
                cursor.execute(
                    "REPLACE INTO ops_sessions "
                    "(session_id, status, created_at, updated_at, "
                    " log_summary_json, diagnosis_result_json, repair_suggestion_json, "
                    " messages_json, error_message, extra_json) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        session_id,
                        data.get("status", "pending"),
                        created_at,
                        now,
                        json.dumps(data.get("log_summary") or {}, ensure_ascii=False, default=str),
                        json.dumps(data.get("diagnosis_result") or {}, ensure_ascii=False, default=str),
                        json.dumps(data.get("repair_suggestion") or {}, ensure_ascii=False, default=str),
                        json.dumps(data.get("messages") or [], ensure_ascii=False, default=str),
                        data.get("error_message", ""),
                        json.dumps(
                            {k: v for k, v in data.items()
                             if k not in ("session_id", "status", "created_at", "updated_at",
                                          "log_summary", "diagnosis_result", "repair_suggestion",
                                          "messages", "error_message")},
                            ensure_ascii=False, default=str,
                        ),
                    ),
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL save_ops_session: %s", e)
            return False

    def load_ops_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """加载运维会话"""
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM ops_sessions WHERE session_id=%s", (session_id,)
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                result = {
                    "session_id": row["session_id"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "error_message": row.get("error_message", ""),
                }
                for col, key in [
                    ("log_summary_json", "log_summary"),
                    ("diagnosis_result_json", "diagnosis_result"),
                    ("repair_suggestion_json", "repair_suggestion"),
                    ("messages_json", "messages"),
                    ("extra_json", "_extra"),
                ]:
                    val = row.get(col)
                    if val:
                        try:
                            result[key] = json.loads(val)
                        except json.JSONDecodeError:
                            result[key] = {} if key != "messages" else []
                    else:
                        result[key] = {} if key != "messages" else []
                # 合并 extra 字段到顶层
                extra = result.pop("_extra", {})
                if isinstance(extra, dict):
                    result.update(extra)
                return result
        except pymysql.Error as e:
            logger.error("MySQL load_ops_session: %s", e)
            return None

    def list_ops_sessions(self) -> List[Dict[str, Any]]:
        """列出所有运维会话（按时间倒序）"""
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM ops_sessions ORDER BY updated_at DESC"
                )
                rows = cursor.fetchall()
                results = []
                for row in rows:
                    item = {
                        "session_id": row["session_id"],
                        "status": row["status"],
                        "created_at": row["created_at"],
                        "updated_at": row["updated_at"],
                    }
                    for col, key in [
                        ("log_summary_json", "log_summary"),
                        ("diagnosis_result_json", "diagnosis_result"),
                        ("repair_suggestion_json", "repair_suggestion"),
                    ]:
                        val = row.get(col)
                        if val:
                            try:
                                item[key] = json.loads(val)
                            except json.JSONDecodeError:
                                item[key] = {}
                        else:
                            item[key] = {}
                    results.append(item)
                return results
        except pymysql.Error:
            return []

    def delete_ops_session(self, session_id: str) -> bool:
        """删除运维会话及其关联的日志/诊断/修复数据"""
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM ops_repairs WHERE session_id=%s", (session_id,))
                cursor.execute("DELETE FROM ops_diagnoses WHERE session_id=%s", (session_id,))
                cursor.execute("DELETE FROM ops_logs WHERE session_id=%s", (session_id,))
                cursor.execute("DELETE FROM ops_sessions WHERE session_id=%s", (session_id,))
                conn.commit()
            return cursor.rowcount > 0
        except pymysql.Error as e:
            logger.error("MySQL delete_ops_session: %s", e)
            return False

    # ================================================================
    #  业务数据 - 运维日志 (ops_logs)
    # ================================================================

    def save_ops_logs(self, session_id: str, data: Dict[str, Any]) -> bool:
        now = datetime.now().isoformat()
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "REPLACE INTO ops_logs (session_id, raw_text, summary_json, collected_at) "
                    "VALUES (%s, %s, %s, %s)",
                    (
                        session_id,
                        data.get("raw_text", ""),
                        json.dumps(data, ensure_ascii=False, default=str),
                        data.get("collected_at", now),
                    ),
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL save_ops_logs: %s", e)
            return False

    def load_ops_logs(self, session_id: str) -> Optional[Dict[str, Any]]:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM ops_logs WHERE session_id=%s", (session_id,)
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return json.loads(row["summary_json"])
        except (pymysql.Error, json.JSONDecodeError) as e:
            logger.error("MySQL load_ops_logs: %s", e)
            return None

    # ================================================================
    #  业务数据 - 运维诊断 (ops_diagnoses)
    # ================================================================

    def save_ops_diagnosis(self, session_id: str, data: Dict[str, Any]) -> bool:
        now = datetime.now().isoformat()
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "REPLACE INTO ops_diagnoses (session_id, diagnosis_json, diagnosed_at) "
                    "VALUES (%s, %s, %s)",
                    (
                        session_id,
                        json.dumps(data, ensure_ascii=False, default=str),
                        data.get("diagnosed_at", now),
                    ),
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL save_ops_diagnosis: %s", e)
            return False

    def load_ops_diagnosis(self, session_id: str) -> Optional[Dict[str, Any]]:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM ops_diagnoses WHERE session_id=%s", (session_id,)
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return json.loads(row["diagnosis_json"])
        except (pymysql.Error, json.JSONDecodeError) as e:
            logger.error("MySQL load_ops_diagnosis: %s", e)
            return None

    # ================================================================
    #  业务数据 - 运维修复 (ops_repairs)
    # ================================================================

    def save_ops_repair(self, session_id: str, data: Dict[str, Any]) -> bool:
        now = datetime.now().isoformat()
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "REPLACE INTO ops_repairs (session_id, suggestion_json, generated_at) "
                    "VALUES (%s, %s, %s)",
                    (
                        session_id,
                        json.dumps(data, ensure_ascii=False, default=str),
                        data.get("generated_at", now),
                    ),
                )
                conn.commit()
            return True
        except pymysql.Error as e:
            logger.error("MySQL save_ops_repair: %s", e)
            return False

    def load_ops_repair(self, session_id: str) -> Optional[Dict[str, Any]]:
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM ops_repairs WHERE session_id=%s", (session_id,)
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return json.loads(row["suggestion_json"])
        except (pymysql.Error, json.JSONDecodeError) as e:
            logger.error("MySQL load_ops_repair: %s", e)
            return None
