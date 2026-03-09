"""
Core模块：包含防篡改机制的核心组件
"""
from .hash_validator import (
    HashValidator,
    MemoryRecordWithHash,
    TamperDetectedException,
    TamperDetectionResult
)
from .enhanced_state import (
    EnhancedState,
    EnhancedStateMetadata
)
from .safe_memory_saver import (
    SafeMemorySaver,
    TamperLog
)

__all__ = [
    "HashValidator",
    "MemoryRecordWithHash",
    "TamperDetectedException",
    "TamperDetectionResult",
    "EnhancedState",
    "EnhancedStateMetadata",
    "SafeMemorySaver",
    "TamperLog"
]
