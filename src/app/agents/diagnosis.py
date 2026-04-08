"""
Agent 2 - DiagnosisAgent

职责：
  1. 从 LangGraph State 中读取日志摘要
  2. 分析错误模式，识别故障类型
  3. 评估系统健康度和风险等级
  4. 将诊断结果写入 State（Memory）
  5. 持久化到文件存储
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List

from langchain_core.messages import AIMessage

from src.app import file_store
from src.app.models import DiagnosisResult, FaultInfo

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------ #
#  故障规则引擎（基于关键字匹配 + 模式识别）
# ------------------------------------------------------------------ #

FAULT_RULES: List[Dict[str, Any]] = [
    {
        "keywords": ["OOM", "OutOfMemory", "out of memory", "MemoryError", "heap space", "内存不足"],
        "fault_type": "内存溢出",
        "severity": "critical",
        "component": "JVM/进程内存",
        "root_cause": "应用内存使用超出限制，可能存在内存泄漏或配置不当",
    },
    {
        "keywords": ["Connection refused", "connection reset", "Connection timed out", "ETIMEDOUT", "连接超时"],
        "fault_type": "网络连接故障",
        "severity": "high",
        "component": "网络/连接池",
        "root_cause": "目标服务不可达或网络异常，可能是服务宕机或防火墙规则变更",
    },
    {
        "keywords": ["disk full", "No space left", "磁盘空间不足", "ENOSPC"],
        "fault_type": "磁盘空间不足",
        "severity": "critical",
        "component": "磁盘存储",
        "root_cause": "磁盘使用率达到上限，日志或临时文件未及时清理",
    },
    {
        "keywords": ["CPU usage", "cpu 100%", "high cpu", "CPU负载", "Load average"],
        "fault_type": "CPU过载",
        "severity": "high",
        "component": "CPU",
        "root_cause": "计算密集型任务或死循环导致CPU资源耗尽",
    },
    {
        "keywords": ["timeout", "Timeout", "请求超时", "gateway timeout", "504"],
        "fault_type": "请求超时",
        "severity": "medium",
        "component": "应用服务",
        "root_cause": "下游服务响应过慢或存在性能瓶颈",
    },
    {
        "keywords": ["NullPointerException", "AttributeError", "TypeError", "空指针"],
        "fault_type": "代码异常",
        "severity": "medium",
        "component": "应用代码",
        "root_cause": "程序逻辑错误，存在未处理的空值或类型不匹配",
    },
    {
        "keywords": ["authentication failed", "401", "403", "Unauthorized", "Forbidden", "认证失败", "权限不足"],
        "fault_type": "认证/授权故障",
        "severity": "high",
        "component": "安全/权限",
        "root_cause": "凭据失效或权限配置错误",
    },
    {
        "keywords": ["database", "SQL", "deadlock", "lock wait", "数据库", "死锁"],
        "fault_type": "数据库故障",
        "severity": "high",
        "component": "数据库",
        "root_cause": "数据库连接异常、死锁或查询性能问题",
    },
    {
        "keywords": ["killed", "Segmentation fault", "core dumped", "SIGSEGV", "进程崩溃"],
        "fault_type": "进程崩溃",
        "severity": "critical",
        "component": "操作系统/进程",
        "root_cause": "进程被系统终止或发生段错误",
    },
    {
        "keywords": ["FileNotFoundError", "No such file", "文件未找到", "ENOENT"],
        "fault_type": "文件缺失",
        "severity": "medium",
        "component": "文件系统",
        "root_cause": "依赖的配置文件或资源文件不存在",
    },
]


def _match_faults(log_summary: Dict[str, Any]) -> List[FaultInfo]:
    """基于规则匹配识别故障"""
    faults: List[FaultInfo] = []
    error_messages = log_summary.get("error_messages", [])
    parsed_logs = log_summary.get("parsed_logs", [])

    # 将所有日志消息合并为可搜索文本
    all_text = "\n".join(error_messages)
    for log in parsed_logs:
        if log.get("level") in ("ERROR", "CRITICAL", "WARNING"):
            all_text += "\n" + log.get("message", "")

    matched_types = set()
    for rule in FAULT_RULES:
        for keyword in rule["keywords"]:
            if keyword.lower() in all_text.lower() and rule["fault_type"] not in matched_types:
                evidence = [
                    msg for msg in error_messages
                    if keyword.lower() in msg.lower()
                ]
                if not evidence:
                    evidence = [
                        log.get("message", "")
                        for log in parsed_logs
                        if keyword.lower() in log.get("message", "").lower()
                    ]

                faults.append(FaultInfo(
                    fault_type=rule["fault_type"],
                    severity=rule["severity"],
                    description=f"检测到{rule['fault_type']}相关问题",
                    affected_component=rule["component"],
                    root_cause=rule["root_cause"],
                    evidence=evidence[:3],
                ))
                matched_types.add(rule["fault_type"])
                break

    return faults


def _assess_health(faults: List[FaultInfo], log_summary: Dict[str, Any]) -> tuple[str, str]:
    """评估系统健康度和风险等级"""
    critical_count = log_summary.get("critical_count", 0)
    error_count = log_summary.get("error_count", 0)

    severity_scores = {"critical": 10, "high": 7, "medium": 4, "low": 1}
    total_score = sum(severity_scores.get(f.severity, 0) for f in faults)
    total_score += critical_count * 5 + error_count * 2

    if total_score >= 20 or any(f.severity == "critical" for f in faults):
        return "危险", "critical"
    elif total_score >= 10:
        return "异常", "high"
    elif total_score >= 5:
        return "警告", "medium"
    elif total_score > 0:
        return "亚健康", "low"
    else:
        return "健康", "none"


def diagnosis_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """DiagnosisAgent —— LangGraph 图节点函数

    从 state["log_summary"] 读取日志摘要，进行故障分析。
    结果写入 state["diagnosis_result"] 并追加到 messages。
    """
    session_id = state.get("session_id", "unknown")
    log_summary = state.get("log_summary", {})

    logger.info("[DiagnosisAgent] 开始分析 session=%s", session_id)

    # 故障识别
    faults = _match_faults(log_summary)
    overall_health, risk_level = _assess_health(faults, log_summary)

    # 构建诊断摘要
    if faults:
        summary_parts = [f"发现 {len(faults)} 个故障:"]
        for i, f in enumerate(faults, 1):
            summary_parts.append(f"  {i}. [{f.severity.upper()}] {f.fault_type} - {f.affected_component}")
        summary_text = "\n".join(summary_parts)
    else:
        summary_text = "未发现明显故障，系统运行正常。"

    result = DiagnosisResult(
        faults=faults,
        overall_health=overall_health,
        risk_level=risk_level,
        summary=summary_text,
    )

    # 持久化
    file_store.save_diagnosis(session_id, {
        "session_id": session_id,
        "diagnosis": result.model_dump(),
        "diagnosed_at": datetime.now().isoformat(),
    })

    # 构建消息
    msg_content = (
        f"🔍 故障分析完成\n"
        f"  系统健康度: {overall_health}\n"
        f"  风险等级: {risk_level}\n"
        f"  发现故障: {len(faults)} 个\n"
        f"  {summary_text}"
    )

    return {
        "messages": [AIMessage(content=msg_content, name="DiagnosisAgent")],
        "diagnosis_result": result.model_dump(),
        "workflow_status": "diagnosing_done",
    }
