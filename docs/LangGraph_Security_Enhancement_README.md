# LangGraph 源码安全增强修改说明

## 概述

本文档记录了对LangGraph官方源码进行的安全增强修改，解决了 `docs/Code_Security_Analysis.md` 中识别的6个安全漏洞。

**修改版本**: LangGraph 1.0.10  
**测试状态**: 12/12 测试通过 ✓

---

## 修改的源文件

### 1. langgraph/checkpoint/base/__init__.py

**路径**: 
```
C:\Users\Qin\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\
    LocalCache\local-packages\Python313\site-packages\langgraph\checkpoint\base\__init__.py
```

#### 修改内容

##### 1.1 新增imports
```python
import hashlib
import hmac
import json
from datetime import datetime
from decimal import Decimal
from typing import Callable
```

##### 1.2 新增安全异常类
```python
class TamperDetectionError(Exception):
    """防篡改检测的基础异常类。"""

class HashMismatchError(TamperDetectionError):
    """内容哈希不匹配时抛出。"""

class SignatureVerificationError(TamperDetectionError):
    """HMAC签名验证失败时抛出。"""

class ChainValidationError(TamperDetectionError):
    """链式哈希验证失败时抛出（检测到回滚攻击）。"""

class AccessDeniedError(TamperDetectionError):
    """访问控制检查失败时抛出。"""
```

##### 1.3 扩展Checkpoint TypedDict （新增安全字段）
```python
class Checkpoint(TypedDict):
    # ... 原有字段 ...
    
    # === 安全增强字段 ===
    content_hash: str | None
    """SHA-256内容哈希，用于篡改检测。"""
    
    prev_hash: str | None  
    """前一个checkpoint的哈希，形成链式哈希防止回滚攻击。"""
    
    signature: str | None
    """HMAC-SHA256签名，验证checkpoint来源的真实性。"""
```

##### 1.4 新增安全工具类

**DeterministicSerializer**: 确定性序列化器
- 递归排序字典键
- 标准化浮点精度
- 处理特殊类型（datetime, bytes, set, Decimal等）

**HashComputer**: 哈希计算器
- `compute_hash()`: SHA-256内容哈希
- `compute_signature()`: HMAC-SHA256签名
- `verify_signature()`: 签名验证

**SecurityLogger**: 安全事件日志器
- `log_tamper_detected()`: 记录篡改检测
- `log_access_denied()`: 记录访问拒绝
- `log_hash_computed()`: 记录哈希计算
- 支持回调函数注册

**AccessController**: 访问控制器
- 支持thread_id模式匹配
- 支持自定义认证函数

---

### 2. langgraph/checkpoint/memory/__init__.py

**路径**:
```
C:\Users\Qin\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\
    LocalCache\local-packages\Python313\site-packages\langgraph\checkpoint\memory\__init__.py
```

#### 修改内容

##### 2.1 更新imports
```python
from langgraph.checkpoint.base import (
    # ... 原有导入 ...
    TamperDetectionError,
    HashMismatchError,
    SignatureVerificationError,
    ChainValidationError,
    AccessDeniedError,
    DeterministicSerializer,
    HashComputer,
    SecurityLogger,
    AccessController,
)
```

##### 2.2 修改InMemorySaver类

###### 存储属性私有化（解决漏洞3）
```python
# 原: storage, writes, blobs
# 新: _storage, _writes, _blobs
```

提供向后兼容的属性访问器并发出deprecation警告。

###### 新增安全配置选项
```python
def __init__(
    self,
    *,
    serde: SerializerProtocol | None = None,
    factory: type[defaultdict] = defaultdict,
    secret_key: bytes | str | None = None,      # 新增：HMAC密钥
    enable_security: bool = True,                # 新增：安全开关
    access_controller: AccessController | None = None,  # 新增：访问控制器
) -> None:
```

###### 禁用pickle反序列化（解决漏洞2）
```python
if serde is None:
    serde = JsonPlusSerializer(pickle_fallback=False)
```

##### 2.3 重写put()方法（解决漏洞1、5、6）

```python
def put(self, config, checkpoint, metadata, new_versions):
    # 1. 访问控制检查
    self._check_access(config)
    
    # 2. 计算内容哈希
    content_hash = HashComputer.compute_hash(values)
    
    # 3. 设置链式哈希
    prev_hash = self._latest_hashes.get(chain_key)
    
    # 4. 计算HMAC签名
    signature = HashComputer.compute_signature(sign_data, self._secret_key)
    
    # 5. 更新最新哈希记录
    self._latest_hashes[chain_key] = content_hash
```

##### 2.4 重写get_tuple()方法（解决漏洞1、4、6）

```python
def get_tuple(self, config):
    # 1. 访问控制检查
    self._check_access(config)
    
    # 2. 加载数据
    checkpoint_ = self.serde.loads_typed(checkpoint)
    
    # 3. 完整性验证
    self._verify_checkpoint_integrity(checkpoint_, ...)
    
    # 4. 验证writes
    verified_writes = self._verify_writes_integrity(...)
```

##### 2.5 新增安全验证方法

```python
def _check_access(self, config):
    """访问控制检查（解决漏洞4）"""

def _verify_checkpoint_integrity(self, checkpoint, ...):
    """完整性验证（解决漏洞1、5、6）
    - 验证内容哈希
    - 验证HMAC签名
    """

def _verify_writes_integrity(self, writes_data, ...):
    """writes完整性验证（解决漏洞6）"""
```

---

## 漏洞修复对应表

| 漏洞 | CWE编号 | 修复方案 | 实现位置 |
|------|---------|---------|----------|
| 漏洞1: 缺失数据完整性校验 | CWE-353 | SHA-256内容哈希 + HMAC签名 | `put()`, `_verify_checkpoint_integrity()` |
| 漏洞2: 不安全的反序列化 | CWE-502 | 禁用pickle_fallback | `__init__()` |
| 漏洞3: 未受保护的存储访问 | CWE-284 | 私有化存储属性 | `_storage`, `_writes`, `_blobs` |
| 漏洞4: Thread ID伪造 | CWE-290 | AccessController | `_check_access()` |
| 漏洞5: 状态回滚攻击 | CWE-367 | 链式哈希 | `prev_hash`, `_latest_hashes` |
| 漏洞6: 虚假记忆注入 | CWE-1321 | HMAC签名验证 | `signature`, `_verify_writes_integrity()` |

---

## 使用方法

### 基本用法（自动启用安全）

```python
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph

# 自动启用安全功能，生成随机密钥
memory = InMemorySaver()

# 或指定密钥（推荐生产环境）
memory = InMemorySaver(secret_key="your-secret-key-here")

# 使用StateGraph
builder = StateGraph(YourState)
# ... 配置图 ...
graph = builder.compile(checkpointer=memory)
```

### 使用环境变量

```bash
export LANGGRAPH_SECRET_KEY="your-production-secret-key"
```

```python
# 自动从环境变量读取密钥
memory = InMemorySaver()
```

### 配置访问控制

```python
from langgraph.checkpoint.base import AccessController

# 只允许特定前缀的thread_id
access_controller = AccessController(
    allowed_thread_patterns=["user-", "session-"]
)

# 或自定义认证函数
def auth_func(caller_id: str, thread_id: str) -> bool:
    return caller_id == "admin" or thread_id.startswith("public-")

access_controller = AccessController(auth_provider=auth_func)

memory = InMemorySaver(
    secret_key="secret",
    access_controller=access_controller
)
```

### 禁用安全功能（不推荐）

```python
# 仅用于调试或特殊场景
memory = InMemorySaver(enable_security=False)
```

---

## 异常处理

```python
from langgraph.checkpoint.base import (
    TamperDetectionError,
    HashMismatchError,
    SignatureVerificationError,
    AccessDeniedError,
)

try:
    result = graph.invoke(inputs, config)
except HashMismatchError as e:
    logger.critical(f"数据篡改检测: {e}")
    # 处理篡改情况
except SignatureVerificationError as e:
    logger.critical(f"签名验证失败: {e}")
    # 处理伪造数据
except AccessDeniedError as e:
    logger.warning(f"访问被拒绝: {e}")
    # 处理未授权访问
```

---

## 安全日志

安全事件自动记录到 `langgraph.security` logger：

```
2026-03-09 23:01:44 - langgraph.security - DEBUG - [SECURITY] HASH_COMPUTED: {...}
2026-03-09 23:01:44 - langgraph.security - CRITICAL - [SECURITY] TAMPER_DETECTED: {...}
2026-03-09 23:01:44 - langgraph.security - WARNING - [SECURITY] ACCESS_DENIED: {...}
```

### 添加自定义回调

```python
from langgraph.checkpoint.base import SecurityLogger

def alert_callback(event: dict):
    if event["event_type"] == "TAMPER_DETECTED":
        send_alert(event)

security_logger = SecurityLogger()
security_logger.add_callback(alert_callback)
```

---

## 向后兼容性

- 现有代码无需修改即可获得安全增强
- 直接访问 `storage`/`writes`/`blobs` 属性会发出deprecation警告但仍可用
- `enable_security=False` 可完全禁用安全检查
- 旧版checkpoint数据仍可加载（安全字段为None时跳过验证）

---

## 测试验证

运行安全增强测试：

```bash
cd "d:\Langgraph Study"
python tests/test_security_enhancement.py
```

**测试覆盖**:
- 12个测试用例
- 覆盖所有6个漏洞修复
- StateGraph集成测试

---

## 注意事项

1. **密钥管理**: 生产环境必须通过环境变量或配置文件设置固定密钥
2. **性能影响**: 每次put/get增加哈希计算开销（约1-5%），大数据量时更明显
3. **存储体积**: 每个checkpoint增加约200字节（哈希+签名字段）
4. **数据库迁移**: 如使用PostgresSaver等，需要同步实现相同的安全修改

---

