# 智能日志运维系统 / 多 Agent 记忆防篡改机制

基于 LangGraph 的多 Agent 系统记忆防篡改机制设计与实现。核心目标：针对 LangGraph 的 MemorySaver 组件缺乏数据完整性防护的问题，设计基于 SHA-256 哈希算法的轻量级防篡改机制并集成到 LangGraph 框架中，最终通过三个 Agent（日志采集 → 故障诊断 → 修复建议）的智能日志运维场景进行演示验证。

## 语言

**防篡改 (Tamper Proof)**：
一种数据完整性保护机制，通过 SHA-256 哈希算法对记忆数据绑定哈希值，在读取时自动校验，检测篡改。
_Avoid_：加密、签名（防篡改不提供机密性，仅提供完整性验证）

**记忆 (Memory)**：
多 Agent 协作中由 LangGraph 状态图维护的共享状态数据，每当 Agent 节点执行完毕时自动持久化为一个检查点。
_Avoid_：缓存、存储（Memory 特指 LangGraph 工作流内部的运行时状态，不是通用的数据存储概念）

**检查点 (Checkpoint)**：
LangGraph 中记忆的持久化单元，每次 Agent 节点执行完毕后由 MemorySaver 自动保存，包含 `channel_values`、`metadata` 等字段。
_Avoid_：快照、版本

**确定性序列化 (Deterministic Serialization)**：
确保相同数据每次序列化结果完全一致的技术，是哈希计算的基础。通过递归排序字典键、标准化浮点数精度、统一日期格式等手段实现。
_Avoid_：序列化（缺少"确定性"的限定，普通序列化不保证结果一致性）

**哈希绑定 (Hash Binding)**：
将原始数据与其 SHA-256 哈希值一同封装在 `HashableData` 容器中的操作，写入时计算并存储哈希，读取时重新计算并比对。
_Avoid_：哈希存储、哈希附加

**篡改检测 (Tamper Detection)**：
读取数据时自动重新计算哈希并与存储的哈希值比对，若不一致则判定数据被篡改，根据严格模式（strict_mode）决定抛出异常还是仅记录日志。
_Avoid_：完整性检查（范围过宽，完整性检查包含但不限于篡改检测）

**Agent（智能体）**：
工作流中的一个独立处理节点，具有明确的输入/输出职责。本系统中定义了三个 Agent：LogCollectorAgent（日志采集）、DiagnosisAgent（故障诊断）、RepairAgent（修复建议）。
_Avoid_：节点、处理器（语义过于泛化）

**增强状态 (EnhancedState)**：
继承 LangGraph 原生 State 并扩展 `data_hash` 字段的自定义状态类，是所有开启防篡改保护的工作流的基类。
_Avoid_：安全状态、哈希状态

**适配层 (Adapter Layer)**：
位于 `src/core/` 的模块，负责将核心防篡改引擎（`tamper_proof`）的能力接入 LangGraph 框架，通过继承而非修改 LangGraph 原生组件实现。
_Avoid_：核心层、中间件层

**双写同步 (Dual-Write)**：
存储层的写入策略：先写入 MySQL 持久层，成功后再同步写入 Redis 缓存层。读取策略：优先读取 Redis 缓存，未命中时回源 MySQL 并回填缓存。
_Avoid_：主从复制、读写分离（双写同步是应用层的主动双写，不是数据库层的复制）

**CAS (Compare-And-Swap)**：
一种并发控制技术，与使用读写锁的悲观并发控制不同，CAS 允许多个写入同时进行，仅在提交时检查期望值与当前值是否一致。在 `ThreadSafeLockManager` 中通过读写锁实现了类似效果。

**链式哈希 (Chain Hash)**：
将当前数据的哈希值与前序检查点的哈希值串联计算，形成哈希链，使得任何历史检查点被篡改都会导致后续所有链式哈希失效，以此防御回滚攻击。
_Avoid_：哈希链、哈希序列

**审计日志 (Audit Log)**：
全链路的安全事件记录，覆盖检查点的写入、读取、遍历、篡改检测等操作，同时携带操作者身份（actor_id）以支持事后审计追溯。
_Avoid_：操作日志、事件日志（范围过宽）

**分层执行模型 (Layered Execution Model)**：
论文第2.1节定义的三层嵌套执行边界。会话层（Session）维持跨轮次整体上下文；任务层（Task）对应具体求解目标，拥有独立状态空间；线程层（Thread）是单次执行过程中状态演化与节点调度的直接空间。三层嵌套形成清晰的执行隔离边界，为不同粒度的状态管理和恢复操作提供结构基础。
_Avoid_：流水线、管道（未体现分层嵌套关系）

**恢复前校验 (Verify-before-Restore)**：
论文第3.5节确立的读取路径核心设计原则。从存储中恢复的 checkpoint 必须依次通过内容哈希校验（SHA-256）、来源认证（HMAC）和链式连续性校验（Chain Hash）后，才能向上层 Agent 传递。任一校验失败立即阻断传播并记录审计事件。"能够读取"不等于"可信读取"。
_Avoid_：读取时校验（缺少"恢复前"的时序语义）

**记忆层次 (Memory Hierarchy)**：
论文第2.2节描述的四层记忆组织。消息层（Message）存储当前轮次对话，作用域为单次执行；状态层（State）以类型化状态对象在各节点间流转；检查点层（Checkpoint）由 MemorySaver 在每个节点执行后将状态持久化；会话层（Session）保存跨任务长期知识。
_Avoid_：缓存层次、存储层次（特指 LangGraph 记忆结构）

**四层防御 (Four-Layer Defense)**：
论文第4.2.2节实验验证的四层安全机制拦截分工。SHA-256 哈希校验覆盖内容直接篡改（14/20场景）；HMAC 消息认证应对篡改后重算哈希（2/20场景）；链式哈希校验针对历史回滚与顺序破坏（2/20场景）；RBAC 访问控制拦截未授权来源（2/20场景）。
_Avoid_：安全层、防护层（过于泛化）

**攻击能力 (Attack Capability)**：
论文第2.5.1节定义的三类攻击者能力。第一类：字段内容替换，修改 checkpoint 数据字段但不同步更新 data_hash。第二类：内容篡改后同步重算 SHA-256 并填入 data_hash。第三类：单独替换存储的 data_hash 元数据字段使其与实际内容不匹配。
_Avoid_：攻击类型（攻击能力特指攻击者在防篡改上下文中的具体操作手段）

## 关系

- **防篡改**引擎（`tamper_proof`）提供 **确定性序列化** 和 **哈希绑定** 能力
- **适配层**（`core`）将 **防篡改** 能力接入 LangGraph 的 **检查点（Checkpoint）** 生命周期
- **SafeMemorySaver** 在 **检查点** 写入时注入 **哈希绑定**，读取时执行 **篡改检测**
- **链式哈希** 将多个 **检查点** 串联，形成不可篡改的历史序列
- 三个 **Agent** 通过共享的 **增强状态（EnhancedState）** 顺序执行：LogCollectorAgent → DiagnosisAgent → RepairAgent
- **双写同步** 的数据流向：MySQL（持久层）→ Redis（缓存层）→ Agent / UI
- **审计日志** 记录 **适配层** 中所有安全相关操作的完整上下文
- **监控**（`monitoring.py`）通过 Prometheus 指标采集 **检查点** 操作、**篡改检测** 和存储后端的性能数据

## 示例对话

> **开发人员**："为什么不直接修改 LangGraph 的 MemorySaver 源码添加哈希校验？"
> **领域专家**："**适配层** 的设计原则是对 LangGraph 进行扩展而非修改。**SafeMemorySaver** 继承 InMemorySaver，在关键方法中叠加安全逻辑。这样 LangGraph 升级时只需重新继承，无需重写整个安全层。"

> **开发人员**："篡改检测怎么处理误报？如果序列化结果不一致导致哈希不匹配怎么办？"
> **领域专家**："这就是为什么需要 **确定性序列化**。如果不保证相同数据每次序列化结果一致，哈希校验就会误报。我们的 **DeterministicSerializer** 通过递归排序键、标准化浮点数精度、统一日期格式来解决这个问题。"

> **开发人员**："MySQL 和 Redis 同时写入时，如果 Redis 写入失败会怎么样？"
> **领域专家**："写入策略是 MySQL 先写，Redis 后写。Redis 失败仅记录告警不做回滚——因为 MySQL 已经持久化了。下次读取时如果 Redis 未命中会自动回源 MySQL 并回填缓存。"

> **开发人员**："链式哈希怎么防止回滚攻击？"
> **领域专家**："每个 **检查点** 的链式哈希 = SHA-256(prev_chain_hash : current_data_hash)。如果攻击者试图把 Memory 恢复到一个旧的、未被篡改的检查点，当前检查点的 prev_chain_hash 就无法匹配旧检查点中记录的链式哈希——因为旧检查点当时的链式哈希连接的是更早的数据。"

## 标记的歧义

- **"记忆"（Memory）** 在代码中同时指 "LangGraph 工作流的运行时状态" 和 "存储层中的持久化数据"——在 `tamper_proof` 模块中这两个概念使用相同的 `HashableData` 容器，但在语义上不属于同一抽象层次。建议在讨论中区分：工作流记忆 vs. 持久化数据。
- **"安全" / "Safe" / "Security"**：`SafeMemorySaver`、`SecurityLogger`、`security_utils.py` 中的 "安全" 含义接近但不相同。`SafeMemorySaver` 指 "带防篡改保护的"，`SecurityLogger` 指 "安全事件审计的"，后者不直接提供篡改检测能力。建议在新增模块时避免使用 "安全" 作为前缀。
- **"状态"（State）** 在 `EnhancedState` 中特指 LangGraph 状态图的状态类；在 `tamper_proof/types.py` 的 `HashableData` 中则泛指任意可哈希的数据容器。两者在代码中有转换关系（`EnhancedState.data_hash` 与 `HashableData.data_hash` 对应），但不是相同的概念。
