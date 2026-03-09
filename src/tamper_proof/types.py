"""
防篡改机制 - 类型定义
"""
from dataclasses import dataclass, field
from typing import Dict, Any, Optional
from datetime import datetime


@dataclass
class HashableData:
    """带哈希校验的数据容器
    
    Attributes:
        data: 原始数据字典
        data_hash: SHA-256哈希值（64位十六进制字符串）
        created_at: 创建时间（ISO 8601格式）
        updated_at: 更新时间（ISO 8601格式）
        version: 数据版本号
        source_id: 数据来源标识（可选）
    """
    data: Dict[str, Any]
    data_hash: str
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())
    version: int = 1
    source_id: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为可序列化的字典"""
        return {
            "data": self.data,
            "data_hash": self.data_hash,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "version": self.version,
            "source_id": self.source_id,
        }
    
    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "HashableData":
        """从字典创建实例"""
        return cls(
            data=d["data"],
            data_hash=d["data_hash"],
            created_at=d.get("created_at", datetime.now().isoformat()),
            updated_at=d.get("updated_at", datetime.now().isoformat()),
            version=d.get("version", 1),
            source_id=d.get("source_id"),
        )


@dataclass
class TamperEvent:
    """篡改事件记录
    
    Attributes:
        event_id: 事件唯一ID
        timestamp: 检测时间
        data_key: 被篡改数据的键
        expected_hash: 预期哈希值
        actual_hash: 实际计算的哈希值
        severity: 严重程度
        context: 上下文信息
    """
    event_id: str
    timestamp: str
    data_key: str
    expected_hash: str
    actual_hash: str
    severity: str = "critical"  # "warning" | "critical"
    context: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "data_key": self.data_key,
            "expected_hash": self.expected_hash,
            "actual_hash": self.actual_hash,
            "severity": self.severity,
            "context": self.context,
        }


@dataclass
class HashVerificationResult:
    """哈希校验结果
    
    Attributes:
        is_valid: 是否通过校验
        data_key: 数据键
        expected_hash: 存储的哈希
        computed_hash: 重新计算的哈希
        verification_time_ms: 校验耗时（毫秒）
        error: 错误信息
    """
    is_valid: bool
    data_key: str
    expected_hash: str
    computed_hash: str
    verification_time_ms: float = 0.0
    error: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "data_key": self.data_key,
            "expected_hash": self.expected_hash,
            "computed_hash": self.computed_hash,
            "verification_time_ms": self.verification_time_ms,
            "error": self.error,
        }
