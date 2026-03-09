"""
防篡改机制 - 核心引擎

整合确定性序列化、哈希计算、校验逻辑和日志记录。
提供统一的防篡改数据处理接口。
"""
import time
from datetime import datetime
from typing import Any, Dict, Optional, Callable, List

from .types import HashableData, TamperEvent, HashVerificationResult
from .serializer import DeterministicSerializer, HashComputer
from .exceptions import (
    HashMismatchError,
    HashComputationError,
    DataCorruptionError,
    TamperDetectionError
)
from .logger import TamperLogger, get_default_logger


class TamperProofEngine:
    """防篡改引擎 - 核心类
    
    提供数据的哈希绑定、校验和篡改检测功能。
    
    功能：
    1. 数据包装（wrap）：计算哈希并绑定
    2. 数据校验（verify）：验证哈希完整性
    3. 数据解包（unwrap）：校验并返回原始数据
    4. 批量操作支持
    5. 篡改事件日志记录
    
    Example:
        >>> engine = TamperProofEngine()
        >>> 
        >>> # 写入数据
        >>> data = {"user": "alice", "balance": 1000}
        >>> wrapped = engine.wrap(data, key="user_state")
        >>> print(f"数据哈希: {wrapped.data_hash}")
        >>> 
        >>> # 读取数据（正常情况）
        >>> original = engine.unwrap(wrapped)
        >>> print(f"原始数据: {original}")
        >>> 
        >>> # 模拟篡改
        >>> wrapped.data["balance"] = 999999
        >>> try:
        ...     engine.unwrap(wrapped)  # 抛出异常
        ... except HashMismatchError as e:
        ...     print(f"检测到篡改: {e}")
    """
    
    def __init__(
        self,
        logger: Optional[TamperLogger] = None,
        on_tamper_detected: Optional[Callable[[TamperEvent], None]] = None,
        strict_mode: bool = True,
        float_precision: int = 15
    ):
        """
        初始化防篡改引擎
        
        Args:
            logger: 日志记录器，None则使用默认记录器
            on_tamper_detected: 篡改检测回调函数
            strict_mode: 严格模式（True=篡改时抛异常，False=仅记录日志）
            float_precision: 浮点数精度（小数位数）
        """
        self.serializer = DeterministicSerializer(float_precision=float_precision)
        self.hasher = HashComputer(self.serializer)
        self.logger = logger or get_default_logger()
        self.on_tamper_detected = on_tamper_detected
        self.strict_mode = strict_mode
        
        # 统计信息
        self._stats = {
            "wrap_count": 0,
            "verify_count": 0,
            "tamper_detected_count": 0,
            "total_hash_time_ms": 0.0
        }
    
    # ==================== 写入操作 ====================
    
    def wrap(
        self,
        data: Dict[str, Any],
        key: str = "",
        source_id: Optional[str] = None
    ) -> HashableData:
        """
        将原始数据包装为带哈希的数据容器
        
        写入时自动计算SHA-256哈希值，与数据一同封装。
        
        Args:
            data: 原始数据字典
            key: 数据键标识（用于日志和错误追踪）
            source_id: 数据来源标识（如agent_id）
            
        Returns:
            HashableData: 包含数据、哈希和元数据的容器
            
        Raises:
            HashComputationError: 数据无法序列化
        """
        start_time = time.perf_counter()
        
        try:
            # 计算哈希
            data_hash = self.hasher.compute(data)
            
            # 创建容器
            now = datetime.now().isoformat()
            wrapped = HashableData(
                data=data,
                data_hash=data_hash,
                created_at=now,
                updated_at=now,
                version=1,
                source_id=source_id
            )
            
            # 更新统计
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            self._stats["wrap_count"] += 1
            self._stats["total_hash_time_ms"] += elapsed_ms
            
            return wrapped
            
        except TypeError as e:
            raise HashComputationError(key, e, context={"data_keys": list(data.keys())})
    
    def wrap_with_update(
        self,
        existing: HashableData,
        new_data: Dict[str, Any],
        source_id: Optional[str] = None
    ) -> HashableData:
        """
        更新现有数据并重新计算哈希
        
        保留原始创建时间，更新版本号。
        
        Args:
            existing: 现有的HashableData
            new_data: 新数据
            source_id: 更新来源
            
        Returns:
            新的HashableData实例
        """
        data_hash = self.hasher.compute(new_data)
        
        return HashableData(
            data=new_data,
            data_hash=data_hash,
            created_at=existing.created_at,
            updated_at=datetime.now().isoformat(),
            version=existing.version + 1,
            source_id=source_id or existing.source_id
        )
    
    # ==================== 读取操作 ====================
    
    def verify(
        self,
        hashable_data: HashableData,
        key: str = ""
    ) -> HashVerificationResult:
        """
        验证数据完整性
        
        读取时重新计算哈希并与存储的哈希比对。
        
        Args:
            hashable_data: 带哈希的数据容器
            key: 数据键（用于日志）
            
        Returns:
            HashVerificationResult: 校验结果
        """
        start_time = time.perf_counter()
        
        try:
            # 重新计算哈希
            computed_hash = self.hasher.compute(hashable_data.data)
            
            # 比对
            is_valid = (computed_hash == hashable_data.data_hash)
            
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            self._stats["verify_count"] += 1
            self._stats["total_hash_time_ms"] += elapsed_ms
            
            result = HashVerificationResult(
                is_valid=is_valid,
                data_key=key,
                expected_hash=hashable_data.data_hash,
                computed_hash=computed_hash,
                verification_time_ms=elapsed_ms,
                error=None if is_valid else "哈希不匹配"
            )
            
            # 如果不匹配，记录事件
            if not is_valid:
                self._handle_tamper_detected(
                    key,
                    hashable_data.data_hash,
                    computed_hash,
                    context={
                        "version": hashable_data.version,
                        "source_id": hashable_data.source_id,
                        "created_at": hashable_data.created_at
                    }
                )
            
            return result
            
        except TypeError as e:
            return HashVerificationResult(
                is_valid=False,
                data_key=key,
                expected_hash=hashable_data.data_hash,
                computed_hash="",
                verification_time_ms=(time.perf_counter() - start_time) * 1000,
                error=f"哈希计算失败: {e}"
            )
    
    def unwrap(
        self,
        hashable_data: HashableData,
        key: str = ""
    ) -> Dict[str, Any]:
        """
        验证并解包数据
        
        如果哈希不匹配，根据strict_mode决定是抛出异常还是仅记录日志。
        
        Args:
            hashable_data: 带哈希的数据容器
            key: 数据键
            
        Returns:
            原始数据字典
            
        Raises:
            HashMismatchError: 哈希不匹配（仅strict_mode=True时）
        """
        result = self.verify(hashable_data, key)
        
        if not result.is_valid:
            if self.strict_mode:
                raise HashMismatchError(
                    data_key=key,
                    expected_hash=result.expected_hash,
                    actual_hash=result.computed_hash,
                    context={
                        "version": hashable_data.version,
                        "source_id": hashable_data.source_id
                    }
                )
            # 非严格模式：仅记录日志，仍然返回数据
        
        return hashable_data.data
    
    # ==================== 批量操作 ====================
    
    def wrap_batch(
        self,
        items: Dict[str, Dict[str, Any]],
        source_id: Optional[str] = None
    ) -> Dict[str, HashableData]:
        """
        批量包装多个数据项
        
        Args:
            items: 键->数据的映射
            source_id: 数据来源
            
        Returns:
            键->HashableData的映射
        """
        result = {}
        for key, data in items.items():
            result[key] = self.wrap(data, key=key, source_id=source_id)
        return result
    
    def verify_batch(
        self,
        items: Dict[str, HashableData]
    ) -> Dict[str, HashVerificationResult]:
        """
        批量验证多个数据项
        
        Args:
            items: 键->HashableData的映射
            
        Returns:
            键->校验结果的映射
        """
        result = {}
        for key, hashable_data in items.items():
            result[key] = self.verify(hashable_data, key=key)
        return result
    
    def unwrap_batch(
        self,
        items: Dict[str, HashableData]
    ) -> Dict[str, Dict[str, Any]]:
        """
        批量解包数据
        
        在strict_mode=True时，任何一个失败都会抛出异常。
        
        Args:
            items: 键->HashableData的映射
            
        Returns:
            键->原始数据的映射
        """
        result = {}
        for key, hashable_data in items.items():
            result[key] = self.unwrap(hashable_data, key=key)
        return result
    
    # ==================== 内部方法 ====================
    
    def _handle_tamper_detected(
        self,
        data_key: str,
        expected_hash: str,
        actual_hash: str,
        context: Optional[Dict[str, Any]] = None
    ) -> TamperEvent:
        """处理篡改检测事件"""
        self._stats["tamper_detected_count"] += 1
        
        # 创建并记录事件
        event = self.logger.log_tampering(
            data_key=data_key,
            expected_hash=expected_hash,
            actual_hash=actual_hash,
            severity="critical",
            context=context
        )
        
        # 执行用户回调
        if self.on_tamper_detected:
            try:
                self.on_tamper_detected(event)
            except Exception as e:
                self.logger.logger.error(f"用户回调执行失败: {e}")
        
        return event
    
    # ==================== 工具方法 ====================
    
    def compute_hash(self, data: Any) -> str:
        """直接计算数据哈希（不包装）"""
        return self.hasher.compute(data)
    
    def verify_hash(self, data: Any, expected_hash: str) -> bool:
        """直接验证数据哈希（不使用容器）"""
        return self.hasher.verify(data, expected_hash)
    
    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息"""
        stats = self._stats.copy()
        if stats["wrap_count"] + stats["verify_count"] > 0:
            stats["avg_hash_time_ms"] = (
                stats["total_hash_time_ms"] / 
                (stats["wrap_count"] + stats["verify_count"])
            )
        else:
            stats["avg_hash_time_ms"] = 0.0
        return stats
    
    def reset_stats(self) -> None:
        """重置统计信息"""
        self._stats = {
            "wrap_count": 0,
            "verify_count": 0,
            "tamper_detected_count": 0,
            "total_hash_time_ms": 0.0
        }


# ==================== 便捷函数 ====================

_default_engine: Optional[TamperProofEngine] = None


def get_default_engine() -> TamperProofEngine:
    """获取默认引擎实例"""
    global _default_engine
    if _default_engine is None:
        _default_engine = TamperProofEngine()
    return _default_engine


def wrap_data(data: Dict[str, Any], key: str = "") -> HashableData:
    """便捷函数：包装数据"""
    return get_default_engine().wrap(data, key)


def unwrap_data(hashable_data: HashableData, key: str = "") -> Dict[str, Any]:
    """便捷函数：解包数据"""
    return get_default_engine().unwrap(hashable_data, key)


def verify_data(hashable_data: HashableData, key: str = "") -> HashVerificationResult:
    """便捷函数：验证数据"""
    return get_default_engine().verify(hashable_data, key)
