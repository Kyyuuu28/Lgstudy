"""
Agent 1 - LogCollectorAgent

职责：
  1. 接收原始日志文本
  2. 解析为结构化日志条目
  3. 生成日志摘要
  4. 将结果写入 LangGraph State（Memory）
  5. 持久化到文件存储
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, Dict, List

from langchain_core.messages import AIMessage

from src.app import file_store
from src.app.models import LogEntry, LogLevel, LogSummary

logger = logging.getLogger(__name__)

# 常见日志格式的正则模式
LOG_PATTERNS = [
    # 标准格式: 2024-01-01 12:00:00 ERROR [source] message
    re.compile(
        r"(?P<timestamp>\d{4}-\d{2}-\d{2}[\sT]\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s+"
        r"(?P<level>DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL)\s+"
        r"(?:\[(?P<source>[^\]]+)\]\s+)?"
        r"(?P<message>.+)"
    ),
    # 简化格式: [ERROR] message
    re.compile(
        r"\[(?P<level>DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL)\]\s+"
        r"(?:(?P<source>\S+):\s+)?"
        r"(?P<message>.+)"
    ),
]


def _normalize_level(level_str: str) -> LogLevel:
    """标准化日志等级"""
    mapping = {
        "WARN": LogLevel.WARNING,
        "FATAL": LogLevel.CRITICAL,
    }
    upper = level_str.upper()
    return mapping.get(upper, LogLevel(upper) if upper in LogLevel.__members__ else LogLevel.INFO)


def _parse_raw_logs(raw_text: str) -> List[LogEntry]:
    """将原始日志文本解析为结构化日志条目"""
    entries: List[LogEntry] = []

    for line in raw_text.strip().splitlines():
        line = line.strip()
        if not line:
            continue

        parsed = False
        for pattern in LOG_PATTERNS:
            match = pattern.match(line)
            if match:
                groups = match.groupdict()
                entries.append(LogEntry(
                    timestamp=groups.get("timestamp", datetime.now().isoformat()),
                    level=_normalize_level(groups.get("level", "INFO")),
                    source=groups.get("source", "unknown") or "unknown",
                    message=groups.get("message", line),
                ))
                parsed = True
                break

        if not parsed:
            # 无法解析的行作为 INFO 级别日志
            entries.append(LogEntry(
                timestamp=datetime.now().isoformat(),
                level=LogLevel.INFO,
                source="raw",
                message=line,
            ))

    return entries


def _build_summary(entries: List[LogEntry]) -> LogSummary:
    """根据解析后的日志生成摘要"""
    error_msgs = []
    sources = set()

    for entry in entries:
        sources.add(entry.source)
        if entry.level in (LogLevel.ERROR, LogLevel.CRITICAL):
            error_msgs.append(f"[{entry.level.value}] {entry.source}: {entry.message}")

    timestamps = [e.timestamp for e in entries if e.timestamp]
    time_range = ""
    if timestamps:
        time_range = f"{min(timestamps)} ~ {max(timestamps)}"

    return LogSummary(
        total_count=len(entries),
        error_count=sum(1 for e in entries if e.level == LogLevel.ERROR),
        warning_count=sum(1 for e in entries if e.level == LogLevel.WARNING),
        critical_count=sum(1 for e in entries if e.level == LogLevel.CRITICAL),
        sources=sorted(sources),
        time_range=time_range,
        error_messages=error_msgs,
        parsed_logs=[e.model_dump() for e in entries],
    )


def log_collector_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """LogCollectorAgent —— LangGraph 图节点函数

    从 state["raw_logs"] 读取原始日志文本，解析并生成摘要。
    结果写入 state["log_summary"] 并追加到 messages。

    Args:
        state: LangGraph State 字典

    Returns:
        更新后的 state 字段
    """
    session_id = state.get("session_id", "unknown")
    raw_logs = state.get("raw_logs", "")

    logger.info("[LogCollectorAgent] 开始处理日志 session=%s", session_id)

    # 解析日志
    entries = _parse_raw_logs(raw_logs)
    summary = _build_summary(entries)

    # 持久化到文件存储
    file_store.save_logs(session_id, {
        "session_id": session_id,
        "raw_text": raw_logs,
        "summary": summary.model_dump(),
        "collected_at": datetime.now().isoformat(),
    })

    # 构建消息
    msg_content = (
        f"📋 日志采集完成\n"
        f"  总条数: {summary.total_count}\n"
        f"  错误数: {summary.error_count}\n"
        f"  警告数: {summary.warning_count}\n"
        f"  严重数: {summary.critical_count}\n"
        f"  来源: {', '.join(summary.sources)}\n"
        f"  时间范围: {summary.time_range}"
    )

    return {
        "messages": [AIMessage(content=msg_content, name="LogCollectorAgent")],
        "log_summary": summary.model_dump(),
        "workflow_status": "collecting_done",
    }
