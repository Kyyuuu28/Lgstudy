"""
存储后端 - SQLite 实现

提供基于 SQLite 的记忆条目持久化存储，支持：
  - 会话级隔离
  - 记忆条目 CRUD
  - 事务安全
  - 篡改事件审计表
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import SQLITE_DB_PATH

logger = logging.getLogger(__name__)

_CREATE_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id   TEXT PRIMARY KEY,
    status       TEXT NOT NULL DEFAULT 'pending',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    meta_json    TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS memory_entries (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT    NOT NULL,
    entry_id     TEXT    NOT NULL,
    agent_name   TEXT    NOT NULL DEFAULT '',
    entry_type   TEXT    NOT NULL DEFAULT 'state',
    data_json    TEXT    NOT NULL,
    data_hash    TEXT    NOT NULL DEFAULT '',
    created_at   TEXT    NOT NULL,
    UNIQUE(session_id, entry_id)
);

CREATE INDEX IF NOT EXISTS idx_mem_session ON memory_entries(session_id);
CREATE INDEX IF NOT EXISTS idx_mem_agent   ON memory_entries(agent_name);

CREATE TABLE IF NOT EXISTS tamper_events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id       TEXT    NOT NULL UNIQUE,
    session_id     TEXT    NOT NULL,
    entry_id       TEXT    NOT NULL DEFAULT '',
    scenario_type  TEXT    NOT NULL DEFAULT '',
    expected_hash  TEXT    NOT NULL,
    actual_hash    TEXT    NOT NULL,
    severity       TEXT    NOT NULL DEFAULT 'critical',
    detected_at    TEXT    NOT NULL,
    context_json   TEXT    NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_tamper_session ON tamper_events(session_id);
CREATE INDEX IF NOT EXISTS idx_tamper_type    ON tamper_events(scenario_type);

CREATE TABLE IF NOT EXISTS tool_calls (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT NOT NULL,
    agent_name   TEXT NOT NULL,
    tool_name    TEXT NOT NULL,
    input_json   TEXT NOT NULL DEFAULT '{}',
    output_json  TEXT NOT NULL DEFAULT '{}',
    called_at    TEXT NOT NULL,
    duration_ms  REAL NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_tool_session ON tool_calls(session_id);
"""


class SQLiteMemoryBackend:
    """SQLite 记忆存储后端"""

    def __init__(self, db_path: Optional[str] = None):
        self._db_path = db_path or SQLITE_DB_PATH
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        # 初始化表结构
        with self._get_conn() as conn:
            conn.executescript(_CREATE_TABLES_SQL)

    def _get_conn(self) -> sqlite3.Connection:
        """线程安全获取连接"""
        if not hasattr(self._local, "conn") or self._local.conn is None:
            self._local.conn = sqlite3.connect(self._db_path, timeout=10)
            self._local.conn.row_factory = sqlite3.Row
            self._local.conn.execute("PRAGMA journal_mode=WAL")
            self._local.conn.execute("PRAGMA foreign_keys=ON")
        return self._local.conn

    # ---- 会话 ----

    def create_session(self, session_id: str, meta: Optional[Dict] = None) -> bool:
        now = datetime.now().isoformat()
        try:
            with self._get_conn() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO sessions "
                    "(session_id, status, created_at, updated_at, meta_json) "
                    "VALUES (?, 'pending', ?, ?, ?)",
                    (session_id, now, now, json.dumps(meta or {}, ensure_ascii=False)),
                )
            return True
        except sqlite3.Error as e:
            logger.error("SQLite create_session: %s", e)
            return False

    def update_session_status(self, session_id: str, status: str) -> bool:
        try:
            with self._get_conn() as conn:
                conn.execute(
                    "UPDATE sessions SET status=?, updated_at=? WHERE session_id=?",
                    (status, datetime.now().isoformat(), session_id),
                )
            return True
        except sqlite3.Error as e:
            logger.error("SQLite update_session_status: %s", e)
            return False

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        try:
            row = self._get_conn().execute(
                "SELECT * FROM sessions WHERE session_id=?", (session_id,)
            ).fetchone()
            if row is None:
                return None
            return {
                "session_id": row["session_id"],
                "status": row["status"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "meta": json.loads(row["meta_json"]),
            }
        except (sqlite3.Error, json.JSONDecodeError) as e:
            logger.error("SQLite get_session: %s", e)
            return None

    def list_sessions(self) -> List[Dict[str, Any]]:
        try:
            rows = self._get_conn().execute(
                "SELECT * FROM sessions ORDER BY updated_at DESC"
            ).fetchall()
            return [
                {
                    "session_id": r["session_id"],
                    "status": r["status"],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
        except sqlite3.Error:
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
                conn.execute(
                    "INSERT OR REPLACE INTO memory_entries "
                    "(session_id, entry_id, agent_name, entry_type, data_json, data_hash, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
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
            return True
        except sqlite3.Error as e:
            logger.error("SQLite put_entry: %s", e)
            return False

    def put_batch(
        self,
        session_id: str,
        entries: List[Dict[str, Any]],
    ) -> int:
        """批量写入，entries 每项需含 entry_id, data, 可选 agent_name/entry_type/data_hash"""
        now = datetime.now().isoformat()
        ok = 0
        try:
            with self._get_conn() as conn:
                for e in entries:
                    conn.execute(
                        "INSERT OR REPLACE INTO memory_entries "
                        "(session_id, entry_id, agent_name, entry_type, data_json, data_hash, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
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
            return ok
        except sqlite3.Error as e:
            logger.error("SQLite put_batch: %s", e)
            return ok

    def get_entry(self, session_id: str, entry_id: str) -> Optional[Dict[str, Any]]:
        try:
            row = self._get_conn().execute(
                "SELECT * FROM memory_entries WHERE session_id=? AND entry_id=?",
                (session_id, entry_id),
            ).fetchone()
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
        except (sqlite3.Error, json.JSONDecodeError) as e:
            logger.error("SQLite get_entry: %s", e)
            return None

    def get_all_entries(self, session_id: str) -> List[Dict[str, Any]]:
        try:
            rows = self._get_conn().execute(
                "SELECT * FROM memory_entries WHERE session_id=? ORDER BY id",
                (session_id,),
            ).fetchall()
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
        except (sqlite3.Error, json.JSONDecodeError):
            return []

    def count_entries(self, session_id: str) -> int:
        try:
            row = self._get_conn().execute(
                "SELECT COUNT(*) as cnt FROM memory_entries WHERE session_id=?",
                (session_id,),
            ).fetchone()
            return row["cnt"] if row else 0
        except sqlite3.Error:
            return 0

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
                conn.execute(
                    "INSERT OR REPLACE INTO tamper_events "
                    "(event_id, session_id, entry_id, scenario_type, "
                    "expected_hash, actual_hash, severity, detected_at, context_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
            return True
        except sqlite3.Error as e:
            logger.error("SQLite log_tamper_event: %s", e)
            return False

    def get_tamper_events(
        self, session_id: Optional[str] = None, scenario_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        try:
            sql = "SELECT * FROM tamper_events WHERE 1=1"
            params: list = []
            if session_id:
                sql += " AND session_id=?"
                params.append(session_id)
            if scenario_type:
                sql += " AND scenario_type=?"
                params.append(scenario_type)
            sql += " ORDER BY detected_at"
            rows = self._get_conn().execute(sql, params).fetchall()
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
        except (sqlite3.Error, json.JSONDecodeError):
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
                conn.execute(
                    "INSERT INTO tool_calls "
                    "(session_id, agent_name, tool_name, input_json, output_json, called_at, duration_ms) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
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
            return True
        except sqlite3.Error as e:
            logger.error("SQLite log_tool_call: %s", e)
            return False

    def get_tool_calls(self, session_id: str) -> List[Dict[str, Any]]:
        try:
            rows = self._get_conn().execute(
                "SELECT * FROM tool_calls WHERE session_id=? ORDER BY called_at",
                (session_id,),
            ).fetchall()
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
        except (sqlite3.Error, json.JSONDecodeError):
            return []

    # ---- 统计 ----

    def get_stats(self) -> Dict[str, Any]:
        """获取全局统计"""
        conn = self._get_conn()
        stats = {}
        try:
            stats["total_sessions"] = conn.execute(
                "SELECT COUNT(*) FROM sessions"
            ).fetchone()[0]
            stats["total_entries"] = conn.execute(
                "SELECT COUNT(*) FROM memory_entries"
            ).fetchone()[0]
            stats["total_tamper_events"] = conn.execute(
                "SELECT COUNT(*) FROM tamper_events"
            ).fetchone()[0]
            stats["total_tool_calls"] = conn.execute(
                "SELECT COUNT(*) FROM tool_calls"
            ).fetchone()[0]
            # 按场景分组
            rows = conn.execute(
                "SELECT scenario_type, COUNT(*) as cnt FROM tamper_events GROUP BY scenario_type"
            ).fetchall()
            stats["tamper_by_scenario"] = {r[0]: r[1] for r in rows}
        except sqlite3.Error:
            pass
        return stats

    def close(self) -> None:
        if hasattr(self._local, "conn") and self._local.conn:
            self._local.conn.close()
            self._local.conn = None
