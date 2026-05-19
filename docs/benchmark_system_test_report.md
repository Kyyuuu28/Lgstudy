# Benchmark 测试数据系统测试简报

## 1. 测试目的

使用当前最新的 benchmark 数据，对系统现有的数据导入与读取链路进行一次快速验证，确认：

1. 真实运行日志导出的标准数据集能否被系统成功导入。
2. 导入后，系统能否通过当前存储接口正确读取这些数据。
3. 5 组多 Agent 数据与 20 个篡改场景的结构是否满足当前 benchmark 约束。

## 2. 测试对象

本次使用的数据来源如下：

- 真实运行日志标准数据集：[data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset)
- 多 Agent benchmark 清单：[data/benchmark_suite_real/multi_agent_tasks/manifest.json](data/benchmark_suite_real/multi_agent_tasks/manifest.json)
- 篡改场景清单：[data/benchmark_suite_real/tamper_scenarios/manifest.json](data/benchmark_suite_real/tamper_scenarios/manifest.json)

## 3. 测试方法

本次测试采用三步：

1. 调用导入脚本，将真实运行日志标准数据集导入系统存储层。
2. 通过 `file_store` 和 `SyncStorageBackend` 读取导入后的 benchmark 会话，验证系统读取能力。
3. 读取 benchmark manifest，对多 Agent 组数、记忆条目数、工具调用数、篡改场景数量和篡改校验结果做结构性校验。

## 4. 测试结果

### 4.1 数据导入结果

执行命令：

```powershell
& "d:/Langgraph Study/venv/Scripts/python.exe" .\scripts\import_data.py --source .\data\benchmark_suite_real\petclinic_runs\20260424-165457\dataset --warm-cache
```

导入结果如下：

- 会话 `sessions`：10 条
- 日志 `logs`：10 条
- 诊断 `diagnoses`：10 条
- 修复 `repairs`：10 条
- 错误：0 个
- 缓存预热：0 项

结论：**真实 benchmark 日志数据集已成功导入系统，导入阶段未出现结构错误或写入失败。**

### 4.2 系统读回测试结果

通过 `file_store` 对导入后的 benchmark 会话做读回验证，结果如下：

- `list_sessions()` 能找到全部 `petclinic-bench-001` 到 `petclinic-bench-010` 共 10 个 benchmark 会话。
- 抽样读取的 3 个会话均能正常加载：
  - [petclinic-bench-001.json](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/sessions/petclinic-bench-001.json)
  - [petclinic-bench-002.json](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/sessions/petclinic-bench-002.json)
  - [petclinic-bench-009.json](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/sessions/petclinic-bench-009.json)
- 对上述抽样会话，系统都能成功读取四类数据：
  - session
  - logs
  - diagnosis
  - repair

抽样读回结果：

| 会话 ID | 场景 | 日志条数 | 读取结果 |
|---|---|---:|---|
| `petclinic-bench-001` | `Spring Petclinic - api-gateway` | 89 | 四类数据均可读 |
| `petclinic-bench-002` | `Spring Petclinic - api-gateway.err` | 1 | 四类数据均可读 |
| `petclinic-bench-009` | `Spring Petclinic - visits-service` | 59 | 四类数据均可读 |

结论：**当前系统已经可以基于持久层正确读取新的 benchmark 真实日志数据。**

### 4.3 缓存层结果

本次测试中，`SyncStorageBackend` 返回 `redis_available = false`，且直接访问 `localhost:6379` 时连接被拒绝。因此本轮测试不能把 Redis 作为有效链路给出“通过”结论。

但需要说明的是：

- 即便 Redis 不可用，数据导入仍然成功。
- `file_store` 仍能正确读回 benchmark 数据。

这说明：**当前系统在 Redis 不可用时可以降级到持久层读取，核心功能没有中断。**

## 5. Benchmark 结构校验结果

读取 benchmark manifest 后，得到如下结果：

- 多 Agent 任务组数：5 组
- 每组记忆条目数 `>= 100`：通过
- 每组协作对话轮数 `= 10`：通过
- 每组工具调用数 `= 12`：通过
- 篡改场景数量：20 个
- 20 个篡改场景 `integrity_check_failed = true`：全部通过

示例：

- [multi_agent_tasks/manifest.json](data/benchmark_suite_real/multi_agent_tasks/manifest.json)
- [tamper_scenarios/manifest.json](data/benchmark_suite_real/tamper_scenarios/manifest.json)
- [tamper-001.json](data/benchmark_suite_real/tamper_scenarios/tamper-001.json)

其中 [tamper-001.json](data/benchmark_suite_real/tamper_scenarios/tamper-001.json) 的 `verification_result.is_valid` 为 `false`，表明篡改检测样本已按预期构造并能体现完整性失败。

## 6. 结论

本次使用新的 benchmark 测试数据对系统进行快速验证后，可以得到以下结论：

1. 新的真实 benchmark 日志数据集可以被系统成功导入。
2. 导入后的 benchmark 会话可以通过当前系统存储接口正确读取。
3. 5 组多 Agent 数据和 20 个篡改场景在结构层面全部满足当前 benchmark 设计要求。
4. 当前环境下 Redis 不可用，因此本轮测试结论应表述为：**持久层链路通过，缓存层未完成有效验证。**

## 7. 建议

如果后续要把这份测试进一步升级为“完整系统回归测试”，建议按下面顺序补强：

1. 启动 Redis 后，补跑缓存命中与缓存回源测试。
2. 将 `scripts/test_dataflow.py` 改造成可接收自定义 session 前缀或数据源目录的 benchmark 版本。
3. 对 5 个任务主题分别补一轮受控故障复现实验，使“真实日志”“真实故障”“篡改模拟”三部分证据完全拆开并分别验证。