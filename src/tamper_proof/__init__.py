"""
防篡改机制模块

基于SHA-256哈希算法的数据完整性保护机制。

核心功能：
- 确定性序列化：相同数据每次序列化结果一致
- 哈希绑定：写入时自动计算哈希，与数据绑定存储
- 完整性校验：读取时重新计算哈希并比对
- 篡改检测：哈希不匹配时记录日志并抛出异常

使用示例：
    >>> from src.tamper_proof import TamperProofEngine, HashMismatchError
    >>> 
    >>> # 创建引擎
    >>> engine = TamperProofEngine()
    >>> 
    >>> # 包装数据（自动计算哈希）
    >>> data = {"user": "alice", "balance": 1000}
    >>> wrapped = engine.wrap(data, key="account")
    >>> print(f"哈希: {wrapped.data_hash}")
    >>> 
    >>> # 解包数据（自动校验哈希）
    >>> original = engine.unwrap(wrapped)
    >>> 
    >>> # 模拟篡改
    >>> wrapped.data["balance"] = 999999
    >>> try:
    ...     engine.unwrap(wrapped)
    ... except HashMismatchError as e:
    ...     print(f"检测到篡改!")
"""

# 类型定义
from .types import (
    HashableData,
    TamperEvent,
    HashVerificationResult,
)

# 异常定义
from .exceptions import (
    TamperDetectionError,
    HashMismatchError,
    HashComputationError,
    DataCorruptionError,
    IntegrityCheckDisabledError,
)

# 序列化和哈希
from .serializer import (
    DeterministicSerializer,
    HashComputer,
    deterministic_serialize,
    compute_hash,
    verify_hash,
)

# 日志记录
from .logger import (
    TamperLogger,
    get_default_logger,
    set_default_logger,
)

# 核心引擎
from .core import (
    TamperProofEngine,
    get_default_engine,
    wrap_data,
    unwrap_data,
    verify_data,
)

__all__ = [
    # 类型
    "HashableData",
    "TamperEvent",
    "HashVerificationResult",
    
    # 异常
    "TamperDetectionError",
    "HashMismatchError",
    "HashComputationError",
    "DataCorruptionError",
    "IntegrityCheckDisabledError",
    
    # 序列化
    "DeterministicSerializer",
    "HashComputer",
    "deterministic_serialize",
    "compute_hash",
    "verify_hash",
    
    # 日志
    "TamperLogger",
    "get_default_logger",
    "set_default_logger",
    
    # 核心
    "TamperProofEngine",
    "get_default_engine",
    "wrap_data",
    "unwrap_data",
    "verify_data",
]

__version__ = "1.0.0"
