"""
应用层 - 数据模型

定义日志运维系统中流转的数据结构。
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class LogLevel(str, Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class LogEntry(BaseModel):
    """单条日志记录"""
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())
    level: LogLevel = LogLevel.INFO
    source: str = "unknown"
    message: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)


class LogBatch(BaseModel):
    """日志批次 —— 作为 LogCollectorAgent 的输入"""
    session_id: str = ""
    logs: List[LogEntry] = Field(default_factory=list)
    raw_text: str = ""


class LogSummary(BaseModel):
    """日志摘要 —— LogCollectorAgent 的输出"""
    total_count: int = 0
    error_count: int = 0
    warning_count: int = 0
    critical_count: int = 0
    sources: List[str] = Field(default_factory=list)
    time_range: str = ""
    error_messages: List[str] = Field(default_factory=list)
    parsed_logs: List[Dict[str, Any]] = Field(default_factory=list)


class FaultInfo(BaseModel):
    """故障信息"""
    fault_type: str = ""
    severity: str = "low"
    description: str = ""
    affected_component: str = ""
    root_cause: str = ""
    evidence: List[str] = Field(default_factory=list)


class DiagnosisResult(BaseModel):
    """诊断结果 —— DiagnosisAgent 的输出"""
    faults: List[FaultInfo] = Field(default_factory=list)
    overall_health: str = "unknown"
    risk_level: str = "low"
    summary: str = ""


class RepairAction(BaseModel):
    """修复动作"""
    action_id: int = 0
    title: str = ""
    description: str = ""
    command: str = ""
    priority: str = "medium"
    estimated_impact: str = ""
    risk: str = "low"


class RepairSuggestion(BaseModel):
    """修复建议 —— RepairAgent 的输出"""
    actions: List[RepairAction] = Field(default_factory=list)
    summary: str = ""
    immediate_actions: List[str] = Field(default_factory=list)
    preventive_measures: List[str] = Field(default_factory=list)


class WorkflowStatus(str, Enum):
    PENDING = "pending"
    COLLECTING = "collecting"
    DIAGNOSING = "diagnosing"
    REPAIRING = "repairing"
    COMPLETED = "completed"
    FAILED = "failed"


class WorkflowSession(BaseModel):
    """工作流会话 —— 记录完整诊断流程"""
    session_id: str = ""
    status: WorkflowStatus = WorkflowStatus.PENDING
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    log_summary: Optional[LogSummary] = None
    diagnosis_result: Optional[DiagnosisResult] = None
    repair_suggestion: Optional[RepairSuggestion] = None
    error_message: str = ""
