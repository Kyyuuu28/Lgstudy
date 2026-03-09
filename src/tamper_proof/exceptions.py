"""
防篡改机制 - 异常定义
"""
from typing import Dict, Any, Optional


class TamperDetectionError(Exception):
    """篡改检测基类异常"""
    
    def __init__(self, message: str, context: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.context = context or {}


class HashMismatchError(TamperDetectionError):
    """哈希不匹配异常 - 数据被篡改
    
    当存储的哈希值与重新计算的哈希值不匹配时抛出此异常。
    这通常表示数据在存储后被非法修改。
    
    Attributes:
        data_key: 被篡改数据的键标识
        expected_hash: 存储时记录的预期哈希值
        actual_hash: 读取时重新计算的实际哈希值
        context: 额外的上下文信息（如thread_id, checkpoint_id等）
    """
    
    def __init__(
        self,
        data_key: str,
        expected_hash: str,
        actual_hash: str,
        context: Optional[Dict[str, Any]] = None
    ):
        self.data_key = data_key
        self.expected_hash = expected_hash
        self.actual_hash = actual_hash
        
        message = (
            f"数据篡改检测!\n"
            f"  数据键: '{data_key}'\n"
            f"  预期哈希: {expected_hash[:16]}...{expected_hash[-8:]}\n"
            f"  实际哈希: {actual_hash[:16]}...{actual_hash[-8:]}\n"
            f"  结论: 数据完整性校验失败，可能被非法篡改"
        )
        
        super().__init__(message, context)


class HashComputationError(TamperDetectionError):
    """哈希计算异常 - 无法序列化数据
    
    当数据无法被确定性序列化时抛出此异常。
    可能的原因：
    - 数据包含不可序列化的对象（如函数、类实例）
    - 数据包含循环引用
    - 数据类型不受支持
    
    Attributes:
        data_key: 无法序列化的数据键
        original_error: 原始序列化错误
    """
    
    def __init__(
        self,
        data_key: str,
        original_error: Exception,
        context: Optional[Dict[str, Any]] = None
    ):
        self.data_key = data_key
        self.original_error = original_error
        
        message = (
            f"哈希计算失败!\n"
            f"  数据键: '{data_key}'\n"
            f"  原因: {type(original_error).__name__}: {original_error}\n"
            f"  建议: 检查数据是否包含不可序列化对象"
        )
        
        super().__init__(message, context)


class DataCorruptionError(TamperDetectionError):
    """数据损坏异常 - 无法反序列化
    
    当存储的数据无法被正确解析时抛出此异常。
    这可能表示：
    - 存储介质损坏
    - 数据格式不兼容
    - 严重的数据篡改导致结构破坏
    
    Attributes:
        data_key: 损坏数据的键
        original_error: 原始解析错误
    """
    
    def __init__(
        self,
        data_key: str,
        original_error: Exception,
        context: Optional[Dict[str, Any]] = None
    ):
        self.data_key = data_key
        self.original_error = original_error
        
        message = (
            f"数据损坏!\n"
            f"  数据键: '{data_key}'\n"
            f"  原因: {type(original_error).__name__}: {original_error}\n"
            f"  状态: 数据无法恢复"
        )
        
        super().__init__(message, context)


class IntegrityCheckDisabledError(TamperDetectionError):
    """完整性检查被禁用异常
    
    当尝试对未启用完整性保护的数据进行校验时抛出。
    """
    
    def __init__(self, data_key: str, context: Optional[Dict[str, Any]] = None):
        message = f"数据 '{data_key}' 未启用完整性保护，无法进行校验"
        super().__init__(message, context)
