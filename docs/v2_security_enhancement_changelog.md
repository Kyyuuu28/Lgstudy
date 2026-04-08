# 版本迭代文档 — 安全增强 v2.0

**版本**: v2.0.0  
**日期**: 2026-03-31  
**类型**: 安全增强（重大功能迭代）

---

## 一、版本概述

基于功能需求评审发现的 5 项差距，对 LangGraph 安全增强机制进行全面补全。本次迭代在完全**向后兼容 v1** 的前提下，新增权限控制、并发一致性、HMAC 签名、链式哈希、全链路审计和原子化写入能力。

### 需求对照

| 功能要求 | v1 评分 | v2 评分 | 状态 |
|----------|---------|---------|------|
| 权限控制 | 0/10 | 8/10 | ✅ 新增 |
| 原子化更新 | 4/10 | 8/10 | ✅ 增强 |
| 记忆操作日志溯源 | 5/10 | 9/10 | ✅ 增强 |
| 哈希校验防篡改 | 7/10 | 9/10 | ✅ 增强 |
| 多Agent并发一致性 | 1/10 | 8/10 | ✅ 新增 |

---

## 二、变更清单

### 2.1 新增文件

| 文件 | 说明 |
|------|------|
| `src/core/access_control.py` | RBAC 权限控制模块（AccessController、RolePolicy、Permission） |
| `src/core/concurrency.py` | 按 thread_id 粒度的读写锁管理器（ThreadSafeLockManager） |

### 2.2 修改文件

| 文件 | 变更内容 |
|------|----------|
| `src/core/safe_memory_saver.py` | **重写 v2** — 集成权限控制、并发锁、HMAC、链式哈希、原子化写入 |
| `src/core/security_utils.py` | 新增 `log_checkpoint_write()`、`log_checkpoint_read()`、`log_checkpoint_list()` 审计事件 |
| `src/core/__init__.py` | 导出新模块：AccessController、Permission、RolePolicy、ThreadSafeLockManager |
| `src/tamper_proof/serializer.py` | HashComputer 新增 `compute_hmac()`、`verify_hmac()`、`compute_chain_hash()`、`verify_chain_hash()` |
| `tests/test_security_enhancement.py` | 新增 15 个测试用例（#13~#27），覆盖全部 v2 功能 |

---

## 三、功能详述

### 3.1 权限控制（AccessController）

**文件**: `src/core/access_control.py`

- **基于角色的访问控制 (RBAC)**：每个 Agent 通过 `assign_role()` 绑定角色
- **RolePolicy 策略**：定义角色可访问的 `thread_id` 模式（支持 `fnmatch` 通配符）和权限集合（READ / WRITE / DELETE）
- **内置角色**：`admin`（全权限）、`default`（只读）
- **集成位置**：`SafeMemorySaver._check_access()` 在 put / get_tuple / list 入口处拦截
- **降级兼容**：默认 `enable=False`，不影响 v1 用户

```python
# 使用示例
from src.core import AccessController, RolePolicy, Permission

ctrl = AccessController(enable=True)
ctrl.register_role(RolePolicy(
    role="log_collector",
    allowed_thread_patterns=["session-*"],
    permissions={Permission.READ, Permission.WRITE},
))
ctrl.assign_role("agent-lc-001", "log_collector")

memory = SafeMemorySaver(access_controller=ctrl)
```

**测试覆盖**: #13~#18（6 个测试用例）

---

### 3.2 多 Agent 并发一致性（ThreadSafeLockManager）

**文件**: `src/core/concurrency.py`

- **读写锁 (RWLock)**：读操作可并发、写操作独占
- **按 thread_id 分桶**：不同 thread_id 之间零竞争
- **写者优先**：防止写者饥饿
- **集成位置**：`SafeMemorySaver.put()` 获取写锁，`get_tuple()` / `list()` 获取读锁

```
Agent-A (读 thread-1)  ─┐
Agent-B (读 thread-1)  ─┤  可并发
Agent-C (读 thread-1)  ─┘

Agent-D (写 thread-1)  ──── 独占，阻塞所有读者

Agent-E (读 thread-2)  ──── 与 thread-1 无竞争
```

**测试覆盖**: #19~#20（2 个测试用例）

---

### 3.3 HMAC 签名防篡改

**文件**: `src/tamper_proof/serializer.py` → `HashComputer`

- **HMAC-SHA256 签名**：使用 `secret_key` 对数据计算 HMAC，即使攻击者同时替换数据和 SHA-256 哈希，无密钥也无法伪造签名
- **常量时间比较**：`hmac.compare_digest()` 防止 timing attack
- **集成位置**：`SafeMemorySaver.put()` 在写入时计算并存储 `hmac_sig`；`_verify_tuple()` 在读取时验证
- **降级兼容**：未设置 `secret_key` 时跳过 HMAC 逻辑

```python
memory = SafeMemorySaver(secret_key="my-hmac-secret")
```

**测试覆盖**: #21~#22、#24~#25（4 个测试用例）

---

### 3.4 链式哈希防回滚

**文件**: `src/tamper_proof/serializer.py` → `HashComputer.compute_chain_hash()`

- **链式计算**: `chain_hash = SHA-256(prev_chain_hash : data_hash)`
- **防回滚攻击**：任何历史 checkpoint 被篡改，后续所有链式哈希均失效
- **链头缓存**：`SafeMemorySaver._chain_heads` 按 thread_id 维护最新链头
- **存储字段**：metadata 中新增 `chain_hash` 和 `prev_chain_hash`
- **校验位置**：`_verify_tuple()` 第三层校验

**测试覆盖**: #23~#24（2 个测试用例）

---

### 3.5 全链路审计日志

**文件**: `src/core/security_utils.py` → `SecurityLogger`

v2 新增三类审计事件，所有事件携带 `actor_id`：

| 事件类型 | 触发时机 | 记录内容 |
|----------|----------|----------|
| `CHECKPOINT_WRITE` | put 成功后 | thread_id, checkpoint_id, actor_id, data_hash, hmac_sig, chain_hash |
| `CHECKPOINT_READ` | get_tuple 完成后 | thread_id, checkpoint_id, actor_id, integrity_ok |
| `CHECKPOINT_LIST` | list 遍历完成后 | thread_id, actor_id, count |

与 v1 已有事件（HASH_COMPUTED, HASH_VERIFIED, TAMPER_DETECTED, ACCESS_DENIED）共同构成完整审计链。

**使用 actor_id**：通过 `config["configurable"]["actor_id"]` 传递：
```python
config = {
    "configurable": {
        "thread_id": "session-abc",
        "actor_id": "agent-diagnosis-001",  # 新增
    }
}
```

**测试覆盖**: #26（1 个测试用例）

---

### 3.6 原子化写入与回滚

**文件**: `src/core/safe_memory_saver.py` → `SafeMemorySaver.put()`

- **写锁保护**：整个 put 操作在 `_lock_manager.write(thread_id)` 作用域内完成
- **链头回滚**：如果 `super().put()` 抛出异常，`_chain_heads` 恢复为写入前的值
- **一致性保证**：metadata（哈希、HMAC、链式哈希）在 `super().put()` 之前计算完毕，一次性持久化

**测试覆盖**: #27（1 个测试用例）

---

## 四、测试摘要

| 范围 | 用例数 | 状态 |
|------|--------|------|
| v1 原有测试 (#1~#12) | 12 | ✅ 全部通过 |
| v2 权限控制 (#13~#18) | 6 | ✅ 全部通过 |
| v2 并发锁 (#19~#20) | 2 | ✅ 全部通过 |
| v2 HMAC (#21~#22, #25) | 3 | ✅ 全部通过 |
| v2 链式哈希 (#23~#24) | 2 | ✅ 全部通过 |
| v2 审计日志 (#26) | 1 | ✅ 全部通过 |
| v2 原子化 (#27) | 1 | ✅ 全部通过 |
| **合计** | **27** | **✅ 27/27** |

---

## 五、向后兼容说明

| 场景 | 兼容性 |
|------|--------|
| `SafeMemorySaver()` 无参构造 | ✅ 完全兼容 v1 行为 |
| 不设置 `secret_key` | ✅ 仅使用 SHA-256，跳过 HMAC |
| 不设置 `access_controller` | ✅ 权限控制默认禁用 |
| 旧 checkpoint 无 `hmac_sig`/`chain_hash` | ✅ 校验时自动跳过 |
| v1 测试用例 (#1~#12) | ✅ 全部通过无改动 |

---

## 六、架构图（v2 数据流）

```
Agent 请求 (actor_id + thread_id)
    │
    ▼
┌─────────────────────────────────────┐
│  SafeMemorySaver v2                 │
│                                      │
│  ① AccessController.check_access()  │  ← 权限拦截
│  ② ThreadSafeLockManager.write()    │  ← 并发控制
│  ③ TamperProofEngine.compute_hash() │  ← SHA-256
│  ④ HashComputer.compute_hmac()      │  ← HMAC 签名
│  ⑤ HashComputer.compute_chain_hash()│  ← 链式哈希
│  ⑥ super().put() [写锁保护]         │  ← 原子写入
│  ⑦ SecurityLogger.log_*()           │  ← 审计日志
│                                      │
│  异常 → 链头回滚                     │  ← 回滚保障
└─────────────────────────────────────┘
```

---

## 七、已知限制 & 后续规划

| 项目 | 说明 | 优先级 |
|------|------|--------|
| 文件存储层审计 | `file_store.py` 的 save/load 操作尚未纳入审计日志 | P2 |
| 持久化存储哈希保护 | JSON 文件未受 HMAC 保护，仅内存 checkpoint 受保护 | P2 |
| 分布式锁 | 当前读写锁仅支持单进程，多进程部署需 Redis 分布式锁 | P3 |
| 密钥轮换 | secret_key 目前为静态配置，暂不支持运行时轮换 | P3 |
| DELETE 权限路径 | `SafeMemorySaver` 尚未暴露 delete 接口 | P3 |
