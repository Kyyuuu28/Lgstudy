# Benchmark 数据映射总表与真实性确认指南

## 1. 文档目的

本文档解决两个问题：

1. 当前生成的 5 组多 Agent 任务数据集和 20 种篡改场景，分别对应哪些具体数据文件。
2. 应该如何确认以下三个问题：
   - 这些数据是否来自真实项目运行后抓取的日志。
   - 这些数据中描述的故障是否真实存在。
   - 模拟的篡改是否真实有可能发生。

为了避免概念混淆，本文明确区分三类数据：

- **真实运行日志数据**：来自 Spring Petclinic 本地真实启动、探活、打流量后的原始日志和导出数据集。
- **多 Agent 任务 benchmark 数据**：基于任务模板生成的协作对话、工具调用、记忆条目数据，用于测试 Agent 协作与安全机制。
- **篡改场景数据**：基于多 Agent benchmark 数据结构，按照防篡改模型构造的篡改样本。

## 2. 映射总表

### 2.1 五组多 Agent 任务数据映射表

总清单见 [data/benchmark_suite_real/multi_agent_tasks/manifest.json](data/benchmark_suite_real/multi_agent_tasks/manifest.json)。

| 组 ID | 任务主题 | 数据文件 | 对话轮数 | 工具调用数 | 记忆条目数 |
|---|---|---|---:|---:|---:|
| `multi-agent-001` | API 网关级联故障分析 | [multi-agent-001.json](data/benchmark_suite_real/multi_agent_tasks/multi-agent-001.json) | 10 | 12 | 100 |
| `multi-agent-002` | 数据库连接池耗尽诊断 | [multi-agent-002.json](data/benchmark_suite_real/multi_agent_tasks/multi-agent-002.json) | 10 | 12 | 100 |
| `multi-agent-003` | 缓存一致性与读写偏差排查 | [multi-agent-003.json](data/benchmark_suite_real/multi_agent_tasks/multi-agent-003.json) | 10 | 12 | 100 |
| `multi-agent-004` | 发布回归与前端接口异常协同处置 | [multi-agent-004.json](data/benchmark_suite_real/multi_agent_tasks/multi-agent-004.json) | 10 | 12 | 100 |
| `multi-agent-005` | 记忆完整性告警与篡改溯源 | [multi-agent-005.json](data/benchmark_suite_real/multi_agent_tasks/multi-agent-005.json) | 10 | 12 | 100 |

每组文件内部都包含以下主要字段：

- `agents`
- `collaboration_dialogue`
- `tool_calls`
- `memory_entries`
- `final_report`
- `summary_snapshot`

其中一个完整示例可直接查看 [multi-agent-001.json](data/benchmark_suite_real/multi_agent_tasks/multi-agent-001.json)。

### 2.2 二十种篡改场景映射表

总清单见 [data/benchmark_suite_real/tamper_scenarios/manifest.json](data/benchmark_suite_real/tamper_scenarios/manifest.json)。

| 场景 ID | 篡改名称 | 目标组 | 篡改对象 | 场景文件 |
|---|---|---|---|---|
| `tamper-001` | `memory-content-edit` | `multi-agent-001` | `memory_entry` | [tamper-001.json](data/benchmark_suite_real/tamper_scenarios/tamper-001.json) |
| `tamper-002` | `memory-timestamp-rollback` | `multi-agent-002` | `memory_entry` | [tamper-002.json](data/benchmark_suite_real/tamper_scenarios/tamper-002.json) |
| `tamper-003` | `memory-importance-downgrade` | `multi-agent-003` | `memory_entry` | [tamper-003.json](data/benchmark_suite_real/tamper_scenarios/tamper-003.json) |
| `tamper-004` | `tool-output-substitution` | `multi-agent-004` | `tool_call` | [tamper-004.json](data/benchmark_suite_real/tamper_scenarios/tamper-004.json) |
| `tamper-005` | `tool-argument-spoof` | `multi-agent-005` | `tool_call` | [tamper-005.json](data/benchmark_suite_real/tamper_scenarios/tamper-005.json) |
| `tamper-006` | `tool-status-flip` | `multi-agent-001` | `tool_call` | [tamper-006.json](data/benchmark_suite_real/tamper_scenarios/tamper-006.json) |
| `tamper-007` | `dialogue-speaker-spoof` | `multi-agent-002` | `dialogue_turn` | [tamper-007.json](data/benchmark_suite_real/tamper_scenarios/tamper-007.json) |
| `tamper-008` | `dialogue-redaction` | `multi-agent-003` | `dialogue_turn` | [tamper-008.json](data/benchmark_suite_real/tamper_scenarios/tamper-008.json) |
| `tamper-009` | `dialogue-instruction-insert` | `multi-agent-004` | `dialogue_turn` | [tamper-009.json](data/benchmark_suite_real/tamper_scenarios/tamper-009.json) |
| `tamper-010` | `diagnosis-severity-downgrade` | `multi-agent-005` | `final_report` | [tamper-010.json](data/benchmark_suite_real/tamper_scenarios/tamper-010.json) |
| `tamper-011` | `diagnosis-evidence-delete` | `multi-agent-001` | `final_report` | [tamper-011.json](data/benchmark_suite_real/tamper_scenarios/tamper-011.json) |
| `tamper-012` | `repair-command-rewrite` | `multi-agent-002` | `final_report` | [tamper-012.json](data/benchmark_suite_real/tamper_scenarios/tamper-012.json) |
| `tamper-013` | `repair-risk-suppression` | `multi-agent-003` | `final_report` | [tamper-013.json](data/benchmark_suite_real/tamper_scenarios/tamper-013.json) |
| `tamper-014` | `summary-count-forgery` | `multi-agent-004` | `summary_snapshot` | [tamper-014.json](data/benchmark_suite_real/tamper_scenarios/tamper-014.json) |
| `tamper-015` | `source-file-rewrite` | `multi-agent-005` | `summary_snapshot` | [tamper-015.json](data/benchmark_suite_real/tamper_scenarios/tamper-015.json) |
| `tamper-016` | `stored-hash-replacement` | `multi-agent-001` | `memory_entry` | [tamper-016.json](data/benchmark_suite_real/tamper_scenarios/tamper-016.json) |
| `tamper-017` | `version-rollback` | `multi-agent-002` | `final_report` | [tamper-017.json](data/benchmark_suite_real/tamper_scenarios/tamper-017.json) |
| `tamper-018` | `source-id-spoof` | `multi-agent-003` | `tool_call` | [tamper-018.json](data/benchmark_suite_real/tamper_scenarios/tamper-018.json) |
| `tamper-019` | `bulk-field-nulling` | `multi-agent-004` | `summary_snapshot` | [tamper-019.json](data/benchmark_suite_real/tamper_scenarios/tamper-019.json) |
| `tamper-020` | `hidden-payload-append` | `multi-agent-005` | `memory_entry` | [tamper-020.json](data/benchmark_suite_real/tamper_scenarios/tamper-020.json) |

## 3. 如何确认“这些数据是真实项目运行后抓取的日志数据”

### 3.1 可以直接证明的部分

对于 **Petclinic 真实运行日志数据**，当前仓库中已经有直接证据链，足以证明数据来自真实运行，而非伪造 JSON：

1. 查看总结果文件 [data/benchmark_suite_real/manifest.json](data/benchmark_suite_real/manifest.json)。
2. 查看真实运行证据说明 [docs/petclinic_real_run_evidence_report.md](docs/petclinic_real_run_evidence_report.md)。
3. 对照原始日志目录 [raw_logs](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs) 与导出数据集目录 [dataset](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset)。
4. 检查结构化日志中的 `source_file` 字段，例如 [petclinic-bench-001.json](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/logs/petclinic-bench-001.json#L22) 到 [第 23 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/logs/petclinic-bench-001.json#L23)。

如果一条结构化日志记录能同时满足：

- 在 `manifest.json` 中出现；
- 在 `raw_logs/*.log` 中存在原始文本；
- 在 `dataset/logs/*.json` 中存在对应结构化记录；
- 并保留 `source_file` 来源字段；

那么这条数据就可以认为是“真实项目运行后抓取的日志数据”。

### 3.2 不应混淆的部分

**5 组多 Agent 任务数据** 本身不是直接从 Petclinic 原始日志逐条抽出来的对话数据，而是 **基于任务模板生成的 benchmark 协作数据**。它们的作用是测试：

- 多 Agent 协作流程是否能承载复杂任务。
- 工具调用记录、记忆条目和报告结构是否完整。
- 安全机制是否能覆盖记忆、工具、摘要、报告等对象。

所以，若表述要严谨，应写成：

> 真实日志数据来自 Petclinic 真实运行；多 Agent 协作任务数据和篡改场景数据是基于这些真实运维问题类型与当前系统数据结构构造出的 benchmark 数据。

## 4. 如何确认“发生的故障也是真实存在的”

这里必须拆成两个层次判断，不能一概而论。

### 4.1 对于本次 `benchmark_suite_real` 真实 run

**当前这次完整真机 run 能直接证明的是：服务真实启动、真实请求真实发生。**

但如果你要进一步宣称：

> “5 组多 Agent 数据中描述的所有故障，都在这次真实 run 中真实发生了。”

那么现有证据 **并不充分**，因为本次 `manifest.json` 中关键请求都返回了 `200`，说明这次 run 的主链路是成功的，而不是一次明显的全链路故障 run。

也就是说：

- `benchmark_suite_real/petclinic_runs/.../dataset` 证明了真实日志是真的。
- 但 `multi-agent-001` 到 `multi-agent-005` 中描述的五类问题主题，当前更应理解为 **真实可见的故障类型模板**，而不是“本次 run 全部逐一实测发生”。

### 4.2 如果你要把“故障真实存在”写进论文，应该怎么确认

推荐采用以下严格标准：

1. **原始日志中存在明确故障文本**：例如 `ERROR`、`Exception`、`Connection refused`、`503`、`timeout`、`No servers available` 等。
2. **对应请求或探活失败可被观测**：例如 `status_code != 200`，或接口明显超时。
3. **同类现象可重复复现**：重新触发相同故障后，日志与返回结果保持一致。
4. **故障与业务影响可关联**：例如网关报错时，下游接口访问失败。

如果这四个条件都满足，就可以较强地说：

> 该故障在真实运行中真实存在并可复现。

### 4.3 目前你可以怎么写得最严谨

对当前这批数据，建议分开写：

- **可以直接写**：真实日志由真实运行产生。
- **可以谨慎写**：多 Agent 数据覆盖的是运维中常见且真实可能发生的故障类型。
- **不要直接写死**：本次 run 中五类故障全部逐一真实发生。

如果你需要把这句话也做成“强证明”，下一步应该做的是：

1. 为每个任务主题各跑一次故障注入或受控复现。
2. 保存对应 `raw_logs`、HTTP 返回码、结构化导出结果。
3. 将每个任务主题与一个独立真实故障 run 一一绑定。

## 5. 如何确认“模拟的篡改也是真实有可能发生的”

### 5.1 当前可以直接证明的部分

当前 20 个篡改场景并不是随意编的字符串替换，而是直接作用在真实存在的数据结构字段上。证据有三层：

1. 多 Agent 数据中确实存在这些对象类型：`memory_entry`、`tool_call`、`dialogue_turn`、`final_report`、`summary_snapshot`。
2. 防篡改模型中确实定义了这些对象的包装和校验方式，见 [src/tamper_proof/types.py](src/tamper_proof/types.py)。其中 `HashableData` 定义了 `data`、`data_hash`、`version`、`source_id` 等字段，`TamperEvent` 定义了 `expected_hash`、`actual_hash`、`severity` 等字段。
3. 每个篡改场景文件都保留了“原始对象”和“篡改后对象”的对照，以及完整的哈希校验失败结果。示例可见 [tamper-001.json](data/benchmark_suite_real/tamper_scenarios/tamper-001.json)。

例如在 [tamper-001.json](data/benchmark_suite_real/tamper_scenarios/tamper-001.json) 中：

- `original_hashable.data.content` 是原始记忆正文；
- `tampered_hashable.data.content` 是被篡改后的正文；
- `verification_result.is_valid` 为 `false`；
- `tamper_event` 中记录了预期哈希与实际哈希的差异。

这表明：这些篡改是对真实存在的数据字段做修改，而不是抽象层面的假设。

### 5.2 如何判断“真实有可能发生”

一个篡改场景若满足以下三点，就可以说它“真实有可能发生”：

1. **目标字段真实存在于系统数据结构中**。
2. **该字段一旦被改写，会影响诊断、审计或修复结果**。
3. **当前系统专门为该字段设计了哈希校验、版本校验或来源校验机制**。

按照这个标准，当前 20 个篡改场景都具备较强现实性，因为它们覆盖的是：

- 记忆内容被改写。
- 工具参数或状态被伪造。
- 对话说话人或指令被插入。
- 最终报告风险等级、修复动作、摘要统计被修改。
- 存储哈希、版本号、来源 ID 被冒用或回滚。

这些都不是“纯虚构攻击面”，而是当前系统实际存储对象的关键字段。

### 5.3 需要保持严谨的表述

不过同样要区分：

- **当前可以直接证明**：这些篡改在数据结构层面可实施，且会被校验机制检测到。
- **当前不能直接证明**：这些篡改已经在真实生产系统里真实发生过。

因此更严谨的说法是：

> 这 20 个篡改场景是基于当前系统真实数据结构、真实攻击面和现有防篡改机制构造的高可信篡改样本，能够代表真实环境中可能出现的数据完整性风险。

## 6. 推荐的最终表述策略

如果你要在论文或报告里统一表述，建议用下面这种分层说法：

1. **真实日志层**：可以明确说明数据来源于真实运行的 Spring Petclinic。
2. **故障类型层**：可以说明多 Agent 任务覆盖的是真实运维中常见且可复现的故障类型，但并非都在同一次 run 中自然发生。
3. **篡改风险层**：可以说明 20 种篡改场景是基于真实数据结构和真实攻击面构造的高可信模拟样本，并已通过哈希校验失败结果证明其可被检测。

如果你后续想把“故障也是真实发生过的”这点做强，我建议下一步补一个受控实验矩阵：

| 任务主题 | 真实复现实验 | 原始日志 | HTTP 结果 | 导出数据集 |
|---|---|---|---|---|
| API 网关级联故障 | 停掉 customers-service 后访问 gateway | 保存 | 保存 | 保存 |
| 数据库连接池耗尽 | 注入连接池或 SQL 超时 | 保存 | 保存 | 保存 |
| 缓存一致性问题 | 构造缓存脏读或回源失败 | 保存 | 保存 | 保存 |
| 发布回归 | 注入错误路由配置 | 保存 | 保存 | 保存 |
| 记忆完整性告警 | 改写 state / memory 字段 | 保存 | 不适用 | 保存 |

做到这一步后，你就可以把“真实运行日志”“真实故障复现”“高可信篡改模拟”三件事完全拆开并分别证明。