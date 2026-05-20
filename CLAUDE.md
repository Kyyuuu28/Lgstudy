# Lgstudy — 多 Agent 记忆防篡改机制

基于 LangGraph 的多 Agent 系统记忆防篡改机制。四层架构：核心防篡改引擎 → 适配层（LangGraph 集成） → 应用层（Three-Agent 运维演示） → 存储层（MySQL + Redis 双写）。

## 目录结构

```
src/
├── tamper_proof/          # 核心层：SHA-256 防篡改算法引擎（无外部依赖）
│   ├── core.py            # TamperProofEngine：wrap / unwrap / verify
│   ├── serializer.py      # DeterministicSerializer + HashComputer
│   ├── types.py           # HashableData, TamperEvent, HashVerificationResult
│   ├── exceptions.py      # HashMismatchError, HashComputationError
│   └── logger.py          # TamperLogger（JSONL 文件 + 控制台）
├── core/                  # 适配层：将防篡改接入 LangGraph
│   ├── safe_memory_saver.py    # SafeMemorySaver（继承 InMemorySaver）
│   ├── observed_memory_saver.py# ObservedInMemorySaver（监控埋点版）
│   ├── enhanced_state.py       # EnhancedState（带 data_hash 字段）
│   ├── access_control.py       # RBAC 权限控制
│   ├── concurrency.py          # 读写锁管理器
│   └── security_utils.py       # SecurityLogger 审计日志
├── storage/               # 存储层：MySQL + Redis 双写同步
│   ├── storage_backend.py # SyncStorageBackend 统一接口
│   ├── mysql_backend.py
│   ├── redis_backend.py
│   └── sqlite_backend.py
├── app/                   # 应用层：智能日志运维演示系统
│   ├── api.py             # FastAPI REST 接口
│   ├── workflow.py        # StateGraph 工作流编排
│   ├── models.py          # 数据模型
│   ├── file_store.py      # 存储后端透传层
│   ├── agents/            # 三个 Agent
│   │   ├── log_collector.py
│   │   ├── diagnosis.py
│   │   └── repair.py
│   └── static/            # 前端文件
├── monitoring.py          # Prometheus 监控指标
└── benchmarking/
    └── security_performance.py  # 安全性能基准测试
tests/
├── test_app_frontend_api.py
├── test_security_enhancement.py
├── test_tamper_scenarios.py
├── test_dataset_integration.py
├── test_performance_benchmark.py
└── test_security_benchmark.py
```

## 命令

```bash
# 运行所有测试
pytest

# 运行特定测试
pytest tests/test_tamper_scenarios.py -v

# 启动 FastAPI 服务（需要先启动 MySQL + Redis）
uvicorn src.app.api:app --host 0.0.0.0 --port 8000

# 一键启动（含 MySQL/Redis 检查）
./start.bat

# 启动可观测性栈（Docker Prometheus + Grafana）
./start_observability_stack.bat

# 运行安全基准测试
pytest tests/test_security_benchmark.py --benchmark-only

# 运行性能基准测试
pytest tests/test_performance_benchmark.py --benchmark-only
```

## 依赖

参见 `requirements.txt`。核心依赖：langgraph==1.0.10, fastapi==0.135.1, redis==5.0.1, sqlalchemy==2.0.23, pytest==7.4.3。

## 架构约定

- **分层依赖规则**：`app → core → tamper_proof`，`app → storage`。禁止反向依赖和循环依赖。
- **扩展而非修改**：对 LangGraph 的增强通过继承实现（SafeMemorySaver 继承 InMemorySaver），不修改第三方源码。
- **模块职责**：`tamper_proof/` 无外部依赖（仅 Python 标准库）；`core/` 依赖 LangGraph 和 `tamper_proof`；`app/` 依赖 FastAPI 和 `core`/`storage`。
- **异常设计**：防篡改异常直接继承 `TamperDetectionError`。调用方按需捕获 `HashMismatchError` 或 `HashComputationError`，不应依赖未使用的异常类型。
- **双写策略**：先写 MySQL（持久层），成功后写 Redis（缓存层）。Redis 失败仅告警不回滚。读取时 Redis 优先，未命中回源 MySQL 并回填缓存。
- **测试策略**：篡改场景测试验证 20 种篡改向量的检测准确率；安全增强测试验证序列化/哈希/校验/权限控制的基本功能；前端 API 测试覆盖全链路集成。
- **命名规范**：避免在模块名中使用 "安全"、"Safe"、"Security" 等模糊前缀。优先使用具体名词如 "TamperProof"、"AccessControl"、"Concurrency"。

## 领域语言

参见 [CONTEXT.md](CONTEXT.md)。关键术语：
- **防篡改 (Tamper Proof)**：SHA-256 哈希的数据完整性保护
- **检查点 (Checkpoint)**：LangGraph 记忆持久化单元
- **确定性序列化**：相同数据每次产生相同字节序列
- **链式哈希**：前后检查点哈希串联，防回滚攻击
- **双写同步**：MySQL 持久 + Redis 缓存的写入策略

## 论文强制概念（UI 演示必须体现）

基于论文《基于LangGraph的多Agent系统记忆防篡改机制设计与实现》：

1. **分层执行模型（论文 Fig 2.1）**：Session → Task → Thread 三层嵌套。页面必须展示纵向分层结构，嵌套式信息架构，Checkpoint 属于 Thread 生命周期。
2. **恢复前校验（论文 3.5节）**：checkpoint 恢复后必须经 SHA-256 → HMAC → 链式哈希 三层校验通过才能传递给下游 Agent。
3. **四层防御（论文 4.2.2节）**：SHA-256 哈希校验 / HMAC 消息认证 / 链式哈希校验 / RBAC 访问控制。需展示各层拦截分工与统计。
4. **攻击能力（论文 2.5.1节）**：三类攻击者能力（第一类：字段内容替换，第二类：篡改后同步重算SHA-256哈希，第三类：单独替换data_hash字段）。UI Threat Model 严格按此三类设计，不扩展。
5. **记忆层次（论文 2.2节）**：消息层/状态层/检查点层/会话层四层组织。
6. **五层架构（论文 3.6节 Fig 3.3）**：应用层 → 安全适配层 → 防篡改核心层 → 运行时控制与审计层 → 底层记忆与存储层。
7. **对比验证（论文 4.2节）**：安全系统必须与无保护基线（C0）进行对比展示，验证防篡改机制的有效性。
