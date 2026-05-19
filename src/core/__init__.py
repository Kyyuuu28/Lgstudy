"""
适配层 (core) —— 将防篡改逻辑接入 LangGraph

本层是四层架构中的适配层，向上为应用层提供增强组件，
向下调用核心层 (tamper_proof) 的防篡改引擎。

导出的核心组件：
  - EnhancedState / EnhancedMessagesState: 增强版 State 数据结构
  - SafeMemorySaver: 安全版 MemorySaver（替代 InMemorySaver）
  - SecurityLogger: 安全日志记录器
  - AccessController / Permission / RolePolicy: 权限控制
  - ThreadSafeLockManager: 并发读写锁管理器
"""

from .enhanced_state import (
    EnhancedState,
    EnhancedMessagesState,
    create_enhanced_state,
)

from .safe_memory_saver import SafeMemorySaver
from .observed_memory_saver import ObservedInMemorySaver

from .security_utils import (
    SecurityLogger,
    get_security_logger,
    set_security_logger,
)

from .access_control import (
    AccessController,
    Permission,
    RolePolicy,
    AccessDecision,
)

from .concurrency import (
    ThreadSafeLockManager,
)

__all__ = [
    # State
    "EnhancedState",
    "EnhancedMessagesState",
    "create_enhanced_state",
    # MemorySaver
    "SafeMemorySaver",
    "ObservedInMemorySaver",
    # Security
    "SecurityLogger",
    "get_security_logger",
    "set_security_logger",
    # Access Control
    "AccessController",
    "Permission",
    "RolePolicy",
    "AccessDecision",
    # Concurrency
    "ThreadSafeLockManager",
]
