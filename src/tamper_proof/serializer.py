"""
防篡改机制 - 确定性序列化器

确保相同的数据每次序列化结果完全一致。
这是哈希计算的基础，任何序列化结果的不一致都会导致哈希值不同。

关键策略：
1. 递归排序所有字典的键
2. 标准化浮点数精度
3. 统一日期时间格式
4. 使用紧凑JSON格式（无空格）
5. UTF-8编码
"""
import hashlib
import hmac
import json
from typing import Any, Optional, Union
from datetime import datetime, date, time
from decimal import Decimal
from collections import OrderedDict
from uuid import UUID


class DeterministicSerializer:
    """确定性序列化器
    
    保证相同数据每次序列化结果完全一致。
    
    支持的类型：
    - 基本类型: str, int, float, bool, None
    - 容器类型: dict, list, tuple, set
    - 特殊类型: datetime, date, time, Decimal, UUID, bytes
    
    Example:
        >>> serializer = DeterministicSerializer()
        >>> data = {"b": 2, "a": 1, "c": {"z": 26, "y": 25}}
        >>> result1 = serializer.serialize(data)
        >>> result2 = serializer.serialize(data)
        >>> assert result1 == result2  # 始终相等
    """
    
    # 浮点数精度（小数位数）
    FLOAT_PRECISION = 15
    
    def __init__(self, float_precision: int = 15):
        """
        Args:
            float_precision: 浮点数保留的小数位数，默认15位
        """
        self.float_precision = float_precision
    
    def serialize(self, data: Any) -> bytes:
        """
        将数据序列化为确定性的字节序列
        
        Args:
            data: 要序列化的数据
            
        Returns:
            UTF-8编码的JSON字节序列
            
        Raises:
            TypeError: 数据包含不支持的类型
        """
        # 1. 标准化数据（递归处理）
        normalized = self._normalize(data)
        
        # 2. JSON序列化（紧凑格式，无空格）
        json_str = json.dumps(
            normalized,
            ensure_ascii=False,      # 保留Unicode字符
            sort_keys=True,          # 排序键（虽然已经排序，但双重保险）
            separators=(',', ':'),   # 紧凑格式：无空格
            default=self._json_fallback
        )
        
        # 3. UTF-8编码
        return json_str.encode('utf-8')
    
    def serialize_to_string(self, data: Any) -> str:
        """序列化为字符串（用于调试）"""
        return self.serialize(data).decode('utf-8')
    
    def _normalize(self, obj: Any) -> Any:
        """
        递归标准化数据结构
        
        处理策略：
        - dict: 按键排序，递归处理值
        - list/tuple: 递归处理每个元素
        - set: 排序后转为列表
        - float: 标准化精度
        - datetime: 转为ISO 8601字符串
        - bytes: 转为十六进制字符串
        """
        if obj is None:
            return None
        
        if isinstance(obj, bool):
            # bool必须在int之前检查，因为bool是int的子类
            return obj
        
        if isinstance(obj, int):
            return obj
        
        if isinstance(obj, float):
            return self._normalize_float(obj)
        
        if isinstance(obj, str):
            return obj
        
        if isinstance(obj, bytes):
            # 字节转十六进制字符串
            return {"__type__": "bytes", "value": obj.hex()}
        
        if isinstance(obj, dict):
            # 递归处理，按键排序
            return OrderedDict(
                sorted(
                    ((k, self._normalize(v)) for k, v in obj.items()),
                    key=lambda x: x[0]
                )
            )
        
        if isinstance(obj, (list, tuple)):
            # 递归处理每个元素，保持顺序
            return [self._normalize(item) for item in obj]
        
        if isinstance(obj, set):
            # set无序，需要排序后转为列表
            # 尝试排序，如果元素不可比较则按字符串排序
            try:
                sorted_items = sorted(obj)
            except TypeError:
                sorted_items = sorted(obj, key=str)
            return {
                "__type__": "set",
                "value": [self._normalize(item) for item in sorted_items]
            }
        
        if isinstance(obj, datetime):
            # datetime转ISO 8601，包含微秒
            return {
                "__type__": "datetime",
                "value": obj.isoformat()
            }
        
        if isinstance(obj, date):
            return {
                "__type__": "date",
                "value": obj.isoformat()
            }
        
        if isinstance(obj, time):
            return {
                "__type__": "time",
                "value": obj.isoformat()
            }
        
        if isinstance(obj, Decimal):
            # Decimal转字符串保持精度
            return {
                "__type__": "decimal",
                "value": str(obj)
            }
        
        if isinstance(obj, UUID):
            return {
                "__type__": "uuid",
                "value": str(obj)
            }
        
        # 尝试处理有__dict__属性的对象
        if hasattr(obj, '__dict__'):
            return {
                "__type__": type(obj).__name__,
                "value": self._normalize(obj.__dict__)
            }
        
        # 不支持的类型
        raise TypeError(
            f"不支持的类型: {type(obj).__name__}。"
            f"支持的类型: dict, list, tuple, set, str, int, float, bool, "
            f"None, datetime, date, time, Decimal, UUID, bytes"
        )
    
    def _normalize_float(self, value: float) -> Union[float, str]:
        """
        标准化浮点数
        
        处理特殊值：inf, -inf, nan
        普通值：四舍五入到指定精度
        """
        import math
        
        if math.isnan(value):
            return {"__type__": "float", "value": "nan"}
        if math.isinf(value):
            if value > 0:
                return {"__type__": "float", "value": "inf"}
            else:
                return {"__type__": "float", "value": "-inf"}
        
        # 四舍五入到指定精度，避免浮点数精度问题
        return round(value, self.float_precision)
    
    def _json_fallback(self, obj: Any) -> Any:
        """JSON序列化的后备处理"""
        # 这个方法理论上不会被调用，因为_normalize已处理所有类型
        raise TypeError(f"无法序列化类型: {type(obj).__name__}")


class HashComputer:
    """哈希计算器
    
    使用确定性序列化 + SHA-256计算数据哈希。
    可选 HMAC 签名确保哈希本身不可被伪造。
    
    Example:
        >>> hasher = HashComputer()
        >>> hash1 = hasher.compute({"a": 1, "b": 2})
        >>> hash2 = hasher.compute({"b": 2, "a": 1})  # 键顺序不同
        >>> assert hash1 == hash2  # 哈希值相同
        >>>
        >>> # HMAC 模式
        >>> hasher_hmac = HashComputer(secret_key="my-secret")
        >>> sig = hasher_hmac.compute_hmac({"a": 1})
        >>> assert hasher_hmac.verify_hmac({"a": 1}, sig)
    """
    
    def __init__(
        self,
        serializer: DeterministicSerializer = None,
        secret_key: Optional[str] = None,
    ):
        self.serializer = serializer or DeterministicSerializer()
        self._secret_key = secret_key.encode("utf-8") if secret_key else None
    
    def compute(self, data: Any) -> str:
        """
        计算数据的SHA-256哈希值
        
        Args:
            data: 要计算哈希的数据
            
        Returns:
            64位十六进制哈希字符串
            
        Raises:
            TypeError: 数据包含不可序列化类型
        """
        # 序列化
        serialized = self.serializer.serialize(data)
        
        # 计算SHA-256
        hash_obj = hashlib.sha256(serialized)
        
        return hash_obj.hexdigest()
    
    def verify(self, data: Any, expected_hash: str) -> bool:
        """
        验证数据的哈希值
        
        Args:
            data: 要验证的数据
            expected_hash: 预期的哈希值
            
        Returns:
            True如果哈希匹配，否则False
        """
        computed = self.compute(data)
        return computed == expected_hash

    # ------------------------------------------------------------------ #
    #  HMAC 签名（需要 secret_key）
    # ------------------------------------------------------------------ #

    def compute_hmac(self, data: Any) -> str:
        """使用 HMAC-SHA256 计算数据签名

        即使攻击者同时替换数据和哈希，没有 secret_key 也无法伪造签名。

        Args:
            data: 要签名的数据

        Returns:
            64 位十六进制 HMAC 签名

        Raises:
            RuntimeError: 未设置 secret_key
        """
        if self._secret_key is None:
            raise RuntimeError("HMAC 签名需要设置 secret_key")
        serialized = self.serializer.serialize(data)
        return hmac.new(self._secret_key, serialized, hashlib.sha256).hexdigest()

    def verify_hmac(self, data: Any, expected_sig: str) -> bool:
        """验证 HMAC 签名（常量时间比较防止 timing attack）"""
        if self._secret_key is None:
            raise RuntimeError("HMAC 验证需要设置 secret_key")
        serialized = self.serializer.serialize(data)
        computed = hmac.new(self._secret_key, serialized, hashlib.sha256).hexdigest()
        return hmac.compare_digest(computed, expected_sig)

    # ------------------------------------------------------------------ #
    #  链式哈希（防回滚）
    # ------------------------------------------------------------------ #

    def compute_chain_hash(self, data: Any, prev_hash: str) -> str:
        """计算链式哈希 = SHA-256(prev_hash || data_hash)

        将当前数据哈希与前序哈希串联，使得任何历史 checkpoint
        被篡改都会导致后续所有链式哈希失效。

        Args:
            data: 当前数据
            prev_hash: 前一个 checkpoint 的链式哈希（首条使用空串）

        Returns:
            64 位十六进制链式哈希
        """
        data_hash = self.compute(data)
        combined = f"{prev_hash}:{data_hash}".encode("utf-8")
        return hashlib.sha256(combined).hexdigest()

    def verify_chain_hash(
        self, data: Any, prev_hash: str, expected_chain_hash: str
    ) -> bool:
        """验证链式哈希"""
        computed = self.compute_chain_hash(data, prev_hash)
        return hmac.compare_digest(computed, expected_chain_hash)


# 便捷函数
_default_serializer = DeterministicSerializer()
_default_hasher = HashComputer(_default_serializer)


def deterministic_serialize(data: Any) -> bytes:
    """便捷函数：确定性序列化"""
    return _default_serializer.serialize(data)


def compute_hash(data: Any) -> str:
    """便捷函数：计算SHA-256哈希"""
    return _default_hasher.compute(data)


def verify_hash(data: Any, expected_hash: str) -> bool:
    """便捷函数：验证哈希"""
    return _default_hasher.verify(data, expected_hash)
