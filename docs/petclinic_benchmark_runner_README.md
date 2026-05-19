# Petclinic Benchmark Runner README

## 概述

本说明文档对应以下两个入口：

- [scripts/run_petclinic_benchmark.py](d:/Langgraph%20Study/scripts/run_petclinic_benchmark.py)
- [capture_petclinic_benchmark.bat](d:/Langgraph%20Study/capture_petclinic_benchmark.bat)
- [run_benchmark_regression.bat](d:/Langgraph%20Study/run_benchmark_regression.bat)

该链路会完成两类工作：

1. 可选执行 Spring Petclinic 微服务的构建、启动、健康检查、真实 D01-D05 HTTP 场景流量、日志抓取和标准数据集导出。
2. 基于真实 request record 与真实日志路径，生成 5 组多 Agent 任务数据集，以及 20 种典型篡改场景数据。

当前脚本默认不依赖 Docker，采用本地 Java 进程方式运行 Petclinic。

如果需要把 benchmark 生成和正式回归连成一条实验命令，优先使用 [run_benchmark_regression.bat](d:/Langgraph%20Study/run_benchmark_regression.bat)。

## 前置条件

- Python 已可用，建议直接使用仓库虚拟环境。
- JDK 17 已安装并加入 PATH。
- Spring Petclinic 仓库已存在于 [external/spring-petclinic-microservices](d:/Langgraph%20Study/external/spring-petclinic-microservices)。
- 首次完整运行如果缺少 jar，脚本会自动调用 Petclinic 仓库内的 Maven Wrapper 进行构建。

## 推荐运行方式

### 1. 推荐的完整实验回归方式

适用场景：需要把真实数据抓取和正式回归校验串成一条实验命令。

```bat
run_benchmark_regression.bat --output .\data\benchmark_suite_real
```

如果只想复用已有 benchmark 数据，不重新生成 benchmark 产物，可使用 `--regression-only`，并把回归参数放在 `--` 后面传给 `scripts/test_dataflow.py`：

```bat
run_benchmark_regression.bat --regression-only --output .\data\benchmark_suite_real -- --skip-import --skip-workflow
```

### 2. 推荐的完整真机抓取方式

适用场景：需要重新启动 Petclinic、发真实流量、导出新的真实日志数据集。

```bat
capture_petclinic_benchmark.bat --output .\data\benchmark_suite_real
```

等价 Python 命令：

```powershell
& "d:/Langgraph Study/venv/Scripts/python.exe" .\scripts\run_petclinic_benchmark.py --output .\data\benchmark_suite_real
```

### 3. 复用已有真实 run，重新生成多 Agent 与篡改数据

适用场景：不想重新启动 Java 服务，但输出目录下已经存在至少一次真实 Petclinic 运行结果。

```bat
capture_petclinic_benchmark.bat --skip-petclinic --output .\data\benchmark_suite_real
```

注意：`--skip-petclinic` 不会再回退到模板数据；如果输出目录下没有真实 `traffic_dataset`，脚本会直接失败。

### 4. 仅在 jar 已存在时跳过构建

适用场景：已经确认 Petclinic 各模块 target 下存在可执行 jar，希望缩短启动时间。

```bat
capture_petclinic_benchmark.bat --skip-build --output .\data\benchmark_suite_real
```

### 5. 保留运行中的 Petclinic 进程

适用场景：抓取完成后还想手工继续调接口或排查日志。

```bat
capture_petclinic_benchmark.bat --keep-running --output .\data\benchmark_suite_real
```

### 6. 使用现有 benchmark 数据执行安全性能测试

适用场景：不重新抓取数据，直接对现有 benchmark 产物执行性能量化，验证记忆读写延迟、篡改检测响应、10 Agent 并发一致性以及哈希 CPU/存储开销。

```powershell
& "d:/Langgraph Study/venv/Scripts/python.exe" .\scripts\benchmark_security_performance.py --benchmark-root .\data\benchmark_suite_real --sample-limit 500 --agent-count 10 --ops-per-agent 20
```

脚本会默认输出 JSON 报告到 `benchmark_root/performance_reports/`，并写入以下用于 Ganglia 对齐的元信息：

- `host`
- `pid`
- `started_at_utc`
- `ended_at_utc`

建议在执行窗口内同步查看 Ganglia 的 CPU、内存与磁盘 IO 曲线，再与脚本输出的 Python 原生量化结果一起做综合分析。

## 参数说明

以下参数由 [scripts/run_petclinic_benchmark.py](d:/Langgraph%20Study/scripts/run_petclinic_benchmark.py) 提供：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--petclinic-root` | `external/spring-petclinic-microservices` | Spring Petclinic 仓库根目录 |
| `--output` | `data/benchmark_suite_real` | 输出根目录 |
| `--skip-petclinic` | `false` | 跳过本次抓取，复用输出目录下最近一次真实 Petclinic 运行结果 |
| `--skip-build` | `false` | 跳过 Maven 构建，仅在 jar 已存在时可用 |
| `--keep-running` | `false` | 抓取完成后不主动关闭 Petclinic 进程 |
| `--traffic-rounds` | `10` | 真实 D01-D05 场景轮数；其下限会随 `--memory-count` 自动提高 |
| `--group-count` | `5` | 多 Agent 任务组数 |
| `--memory-count` | `100` | 每组最少记忆条目数，脚本要求不低于 100 |
| `--tamper-count` | `20` | 篡改场景数量 |

[run_benchmark_regression.bat](d:/Langgraph%20Study/run_benchmark_regression.bat) 的参数规则如下：

- `--` 之前的参数全部传给 [capture_petclinic_benchmark.bat](d:/Langgraph%20Study/capture_petclinic_benchmark.bat)
- `--regression-only` 是批处理入口自己的参数，表示跳过 benchmark 生成阶段，只执行正式回归
- `--output <dir>` 会同时作为回归阶段的 `--benchmark-root <dir>`
- `--` 之后的参数原样传给 [scripts/test_dataflow.py](d:/Langgraph%20Study/scripts/test_dataflow.py)

例如：

```bat
run_benchmark_regression.bat --regression-only --output .\data\benchmark_suite_real -- --skip-import --require-redis
```

## 输出目录说明

假设执行命令：

```bat
capture_petclinic_benchmark.bat --output .\data\benchmark_suite_real
```

则输出结构如下：

```text
data/benchmark_suite_real/
├── manifest.json
├── multi_agent_tasks/
│   ├── manifest.json
│   ├── multi-agent-001.json
│   └── ...
├── tamper_scenarios/
│   ├── manifest.json
│   ├── tamper-001.json
│   └── ...
└── petclinic_runs/
    └── <run_id>/
        ├── raw_logs/
        │   ├── api-gateway.log
        │   ├── api-gateway.err.log
        │   └── ...
        ├── traffic_dataset/
        │   ├── traffic_summary.json
        │   ├── dataset/
        │   │   ├── sessions/
        │   │   ├── logs/
        │   │   ├── diagnoses/
        │   │   └── repairs/
        │   └── raw_responses/
        └── dataset/
            ├── sessions/
            ├── logs/
            ├── diagnoses/
            └── repairs/
```

各目录含义：

- `manifest.json`：整次运行的总摘要，包括健康检查结果、真实流量数据集位置、多 Agent 数据集数量、篡改场景数量。
- `multi_agent_tasks/`：5 组多 Agent 协作任务数据，每组默认含 10 轮协作对话、12 条工具调用记录、100 条记忆条目；所有内容都绑定到真实 request record 和真实日志产物。
- `tamper_scenarios/`：20 个典型篡改场景，每个文件都包含原始对象、篡改后对象、校验结果和 tamper event。
- `petclinic_runs/<run_id>/raw_logs/`：本次真实抓取的原始运行日志。
- `petclinic_runs/<run_id>/traffic_dataset/`：真实 D01-D05 流量的请求级数据、原始响应快照和按场景导出的标准 JSON 数据集。
- `petclinic_runs/<run_id>/dataset/`：从本次原始日志转换出的标准 JSON 数据集。

## 本次已验证的真实运行结果

本仓库已在当前环境完成一次完整真机抓取，结果位于：

- 总摘要：[data/benchmark_suite_real/manifest.json](d:/Langgraph%20Study/data/benchmark_suite_real/manifest.json)
- 真实运行目录：[data/benchmark_suite_real/petclinic_runs/20260424-165457](d:/Langgraph%20Study/data/benchmark_suite_real/petclinic_runs/20260424-165457)
- 原始日志目录：[data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs](d:/Langgraph%20Study/data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs)
- 导出数据集目录：[data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset](d:/Langgraph%20Study/data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset)
- 多 Agent 数据集清单：[data/benchmark_suite_real/multi_agent_tasks/manifest.json](d:/Langgraph%20Study/data/benchmark_suite_real/multi_agent_tasks/manifest.json)
- 篡改场景清单：[data/benchmark_suite_real/tamper_scenarios/manifest.json](d:/Langgraph%20Study/data/benchmark_suite_real/tamper_scenarios/manifest.json)

一轮完成后的关键结果应满足：

- 6 个服务全部成功启动并通过健康检查。
- 真实 D01-D05 场景均已执行，并保留 `traffic_summary.json` 与 `raw_responses/`。
- `healthcheck_results` 全部成功，但真实场景数据允许并应包含 404、400、503 或连接失败等异常响应。
- `multi_agent_tasks` 中 5 组数据都来自真实 request record，且每组不少于 100 条记忆条目。

## 推荐的日常使用策略

推荐按下面顺序使用：

1. 首次或环境变更后，优先执行 `run_benchmark_regression.bat --output .\data\benchmark_suite_real`，一次完成抓取和回归。
2. 只想生成 benchmark 数据时，继续使用 `capture_petclinic_benchmark.bat`。
3. 只想复验已有 benchmark 产物时，使用 `run_benchmark_regression.bat --regression-only --output <dir> -- --skip-import`。
4. 当输出目录需要保留历史结果时，每次传入新的 `--output` 或保留 `petclinic_runs/<run_id>` 子目录。
5. 若要人工检查服务状态或补打请求，使用 `--keep-running`，并在验证后自行结束 Java 进程。

## 注意事项

- 当前脚本默认会读取 `raw_logs` 下所有非空 `.log` 文件，因此 `*.err.log` 也可能被转换为独立会话。
- `scripts/test_dataflow.py` 现在会把健康检查与真实故障场景分开校验，不再要求所有真实请求都成功。
- 若端口 `8080`、`8081`、`8082`、`8083`、`8761`、`8888` 已被占用，完整抓取链路会失败。
- 若未指定 `--keep-running`，脚本结束后会自动关闭本次启动的 Petclinic 进程。