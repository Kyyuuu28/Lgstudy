# 基于哈希算法的防篡改机制设计

## 1. 设计概述

### 1.1 设计目标

- **数据完整性保证**：每条记忆数据与其SHA-256哈希值绑定存储
- **自动化校验**：写入时自动计算哈希，读取时自动验证
- **确定性序列化**：相同数据每次序列化结果完全一致
- **异常追踪**：篡改事件自动记录到日志

### 1.2 核心组件

```
┌─────────────────────────────────────────────────────────────┐
│                    防篡改机制架构                             │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌─────────────────┐    ┌─────────────────┐                │
│  │ HashableData    │    │ TamperDetector  │                │
│  │ (数据容器)       │───►│ (篡改检测器)     │                │
│  └─────────────────┘    └─────────────────┘                │
│           │                      │                          │
│           ▼                      ▼                          │
│  ┌─────────────────┐    ┌─────────────────┐                │
│  │ DeterministicSe │    │ TamperLogger    │                │
│  │ rializer        │    │ (日志记录器)     │                │
│  │ (确定性序列化)   │    └─────────────────┘                │
│  └─────────────────┘                                        │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. 数据结构设计

### 2.1 HashableData - 可哈希数据容器

```python
@dataclass
class HashableData:
    """带哈希校验的数据容器"""
    
    # 核心字段
    data: Dict[str, Any]          # 原始数据
    data_hash: str                 # SHA-256哈希值 (64位十六进制)
    
    # 元数据
    created_at: str               # 创建时间 (ISO 8601)
    updated_at: str               # 更新时间 (ISO 8601)
    version: int                  # 数据版本号
    
    # 可选：来源追踪
    source_id: Optional[str]      # 数据来源标识 (agent_id, node_name等)
```

### 2.2 TamperEvent - 篡改事件记录

```python
@dataclass
class TamperEvent:
    """篡改事件记录"""
    
    event_id: str                 # 事件唯一ID
    timestamp: str                # 检测时间
    data_key: str                 # 被篡改数据的键
    expected_hash: str            # 预期哈希值
    actual_hash: str              # 实际计算的哈希值
    severity: str                 # 严重程度: "warning" | "critical"
    context: Dict[str, Any]       # 上下文信息 (thread_id, checkpoint_id等)
```

### 2.3 HashVerificationResult - 校验结果

```python
@dataclass
class HashVerificationResult:
    """哈希校验结果"""
    
    is_valid: bool                # 是否通过校验
    data_key: str                 # 数据键
    expected_hash: str            # 存储的哈希
    computed_hash: str            # 重新计算的哈希
    verification_time_ms: float   # 校验耗时(毫秒)
    error: Optional[str]          # 错误信息(如校验失败原因)
```

---

## 3. 哈希计算流程

### 3.1 确定性序列化流程

```
         输入数据 (Dict)
              │
              ▼
    ┌─────────────────────┐
    │  1. 深度排序键       │  ← 递归排序所有嵌套字典的键
    └─────────────────────┘
              │
              ▼
    ┌─────────────────────┐
    │  2. 类型标准化       │  ← float精度处理, datetime→ISO字符串
    └─────────────────────┘
              │
              ▼
    ┌─────────────────────┐
    │  3. JSON序列化       │  ← sort_keys=True, separators=(',', ':')
    └─────────────────────┘
              │
              ▼
    ┌─────────────────────┐
    │  4. UTF-8编码        │  ← 确保字节级一致性
    └─────────────────────┘
              │
              ▼
    ┌─────────────────────┐
    │  5. SHA-256哈希      │  ← 输出64位十六进制字符串
    └─────────────────────┘
              │
              ▼
         哈希值 (str)
```

### 3.2 写入流程

```
         原始数据
              │
              ▼
    ┌─────────────────────┐
    │  确定性序列化        │
    └─────────────────────┘
              │
              ▼
    ┌─────────────────────┐
    │  计算SHA-256哈希     │
    └─────────────────────┘
              │
              ▼
    ┌─────────────────────┐
    │  创建HashableData    │  ← 数据 + 哈希 + 元数据
    └─────────────────────┘
              │
              ▼
    ┌─────────────────────┐
    │  存储到后端          │
    └─────────────────────┘
```

### 3.3 读取流程

```
    ┌─────────────────────┐
    │  从后端加载数据      │
    └─────────────────────┘
              │
              ▼
    ┌─────────────────────┐
    │  提取存储的哈希值    │
    └─────────────────────┘
              │
              ▼
    ┌─────────────────────┐
    │  重新计算数据哈希    │
    └─────────────────────┘
              │
              ▼
    ┌──────────────────────────────────────┐
    │           哈希比对                    │
    │  ┌────────────┐    ┌────────────┐   │
    │  │ 存储的哈希  │ == │ 计算的哈希  │?  │
    │  └────────────┘    └────────────┘   │
    └──────────────────────────────────────┘
              │
       ┌──────┴──────┐
       │             │
    匹配 ✓        不匹配 ✗
       │             │
       ▼             ▼
   返回数据     抛出异常 + 记录日志
```

---

## 4. 异常机制设计

### 4.1 异常类层次

```python
class TamperDetectionError(Exception):
    """篡改检测基类异常"""
    pass

class HashMismatchError(TamperDetectionError):
    """哈希不匹配异常 - 数据被篡改"""
    def __init__(self, data_key, expected_hash, actual_hash, context=None):
        self.data_key = data_key
        self.expected_hash = expected_hash
        self.actual_hash = actual_hash
        self.context = context or {}
        super().__init__(
            f"数据篡改检测: key='{data_key}' "
            f"expected={expected_hash[:16]}... actual={actual_hash[:16]}..."
        )

class HashComputationError(TamperDetectionError):
    """哈希计算异常 - 无法序列化数据"""
    pass

class DataCorruptionError(TamperDetectionError):
    """数据损坏异常 - 无法反序列化"""
    pass
```

### 4.2 异常处理策略

| 异常类型 | 处理策略 | 日志级别 |
|---------|---------|---------|
| HashMismatchError | 拒绝数据 + 记录篡改事件 + 可选回调 | CRITICAL |
| HashComputationError | 重试一次 → 失败则拒绝 | ERROR |
| DataCorruptionError | 标记数据为损坏 + 返回None或默认值 | ERROR |

---

## 5. 日志记录设计

### 5.1 日志格式

```json
{
  "timestamp": "2026-03-09T12:30:45.123456",
  "level": "CRITICAL",
  "event_type": "TAMPER_DETECTED",
  "event_id": "evt_a1b2c3d4e5f6",
  "data": {
    "data_key": "messages",
    "expected_hash": "a1b2c3d4e5f6...",
    "actual_hash": "f6e5d4c3b2a1...",
    "hash_algorithm": "SHA-256",
    "context": {
      "thread_id": "thread-123",
      "checkpoint_id": "cp-456",
      "checkpoint_ns": ""
    }
  },
  "stack_trace": "..."
}
```

### 5.2 日志输出目标

1. **文件日志**: `logs/tamper_events.jsonl` (JSONL格式，便于分析)
2. **标准输出**: 控制台打印 (开发环境)
3. **可选回调**: 支持自定义处理器 (如发送告警)

---

## 6. 接口设计

### 6.1 核心类接口

```python
class TamperProofEngine:
    """防篡改引擎 - 核心接口"""
    
    def __init__(
        self,
        log_path: str = "logs/tamper_events.jsonl",
        on_tamper_detected: Optional[Callable[[TamperEvent], None]] = None,
        strict_mode: bool = True  # True=篡改时抛异常, False=仅记录
    ): ...
    
    # 写入操作
    def wrap(self, data: Dict[str, Any], key: str = "") -> HashableData:
        """将原始数据包装为带哈希的数据容器"""
        ...
    
    # 读取操作
    def verify(self, hashable_data: HashableData) -> HashVerificationResult:
        """验证数据完整性，返回校验结果"""
        ...
    
    def unwrap(self, hashable_data: HashableData) -> Dict[str, Any]:
        """验证并解包数据，失败抛出异常"""
        ...
    
    # 批量操作
    def wrap_batch(self, items: Dict[str, Dict]) -> Dict[str, HashableData]:
        """批量包装多个数据项"""
        ...
    
    def verify_batch(self, items: Dict[str, HashableData]) -> Dict[str, HashVerificationResult]:
        """批量验证多个数据项"""
        ...
```

### 6.2 使用示例

```python
# 初始化引擎
engine = TamperProofEngine(
    log_path="logs/tamper_events.jsonl",
    strict_mode=True
)

# 写入数据
data = {"user": "alice", "balance": 1000, "messages": ["hello", "world"]}
wrapped = engine.wrap(data, key="user_state")
# 存储 wrapped 对象...

# 读取数据
loaded_wrapped = load_from_storage(...)  # 从存储加载
try:
    original_data = engine.unwrap(loaded_wrapped)
    print(f"数据完整: {original_data}")
except HashMismatchError as e:
    print(f"检测到篡改: {e}")
```

---

## 7. 性能考虑

### 7.1 预期性能指标

| 操作 | 数据大小 | 预期耗时 |
|-----|---------|---------|
| 哈希计算 | 1KB | < 0.1ms |
| 哈希计算 | 100KB | < 2ms |
| 哈希计算 | 1MB | < 15ms |
| 批量验证 | 100条×1KB | < 20ms |

### 7.2 优化策略

1. **延迟哈希**: 大数据支持分块计算
2. **哈希缓存**: 未修改数据复用已计算的哈希
3. **并行验证**: 批量操作支持多线程

---

## 8. 文件结构

```
src/tamper_proof/
├── __init__.py           # 模块导出
├── core.py               # 核心引擎实现
├── serializer.py         # 确定性序列化器
├── hasher.py             # 哈希计算器
├── exceptions.py         # 异常定义
├── logger.py             # 日志记录器
├── types.py              # 数据类型定义
└── utils.py              # 工具函数
```
