# Spring Petclinic 真实运行与日志采集证据说明

## 1. 文档目的

本文档用于说明：当前仓库中的一批测试数据并非静态伪造样本，而是通过本地真实启动 Spring Petclinic Microservices、执行探活与业务请求、抓取原始运行日志、再转换为标准 JSON 数据集得到的结果。本文可直接作为论文、项目报告或实验记录中的“实验过程与证据说明”部分使用。

## 2. 运行背景与执行方式

本次实验在 Windows 环境下完成，采用本地 Java 进程方式启动 Spring Petclinic，不依赖 Docker。实验使用的统一编排入口为 [scripts/run_petclinic_benchmark.py](scripts/run_petclinic_benchmark.py)，Windows 一键入口为 [capture_petclinic_benchmark.bat](capture_petclinic_benchmark.bat)。

本次真实运行完成后的总结果见 [data/benchmark_suite_real/manifest.json](data/benchmark_suite_real/manifest.json)，对应的真实运行目录为 [data/benchmark_suite_real/petclinic_runs/20260424-165457](data/benchmark_suite_real/petclinic_runs/20260424-165457)。

## 3. 真实运行成功的直接证据

### 3.1 核心服务已真实启动

本次运行涉及 6 个核心服务，原始启动日志分别保存在 `raw_logs` 目录中。以下证据表明所有服务均成功完成启动：

| 服务 | 启动证据 |
|---|---|
| Config Server | [config-server.log 第 19 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/config-server.log#L19) 显示 `Tomcat started on port 8888`；[第 20 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/config-server.log#L20) 显示 `Started ConfigServerApplication` |
| Discovery Server | [discovery-server.log 第 47 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/discovery-server.log#L47) 显示 `Tomcat started on port 8761`；[第 49 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/discovery-server.log#L49) 显示 `Started DiscoveryServerApplication` |
| Customers Service | [customers-service.log 第 65 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/customers-service.log#L65) 显示 `Tomcat started on port 8081`；[第 67 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/customers-service.log#L67) 显示 `Started CustomersServiceApplication` |
| Visits Service | [visits-service.log 第 65 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/visits-service.log#L65) 显示 `Tomcat started on port 8082`；[第 68 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/visits-service.log#L68) 显示 `Started VisitsServiceApplication` |
| Vets Service | [vets-service.log 第 66 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/vets-service.log#L66) 显示 `Tomcat started on port 8083`；[第 69 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/vets-service.log#L69) 显示 `Started VetsServiceApplication` |
| API Gateway | [api-gateway.log 第 51 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/api-gateway.log#L51) 显示 `Netty started on port 8080`；[第 53 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/api-gateway.log#L53) 显示 `Started ApiGatewayApplication` |

上述 6 组日志共同表明：本次并非只运行了单个服务，而是完整拉起了一个可工作的微服务拓扑。

### 3.2 探活请求和业务请求已真实发生

本次运行不是“只启动不访问”。脚本在服务启动后执行了 3 轮真实探活和业务流量。证据如下：

1. 总结果文件 [data/benchmark_suite_real/manifest.json](data/benchmark_suite_real/manifest.json#L34) 记录了对 `http://localhost:8080/api/gateway/owners/1` 的请求地址；[第 35 行](data/benchmark_suite_real/manifest.json#L35) 记录该请求返回 `status_code: 200`。
2. 同一结果文件 [第 7 行](data/benchmark_suite_real/manifest.json#L7) 记录了本次共导出 `generated_session_count: 10`，说明日志抓取与导出阶段已实际执行。
3. 原始网关日志 [api-gateway.log 第 54 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/api-gateway.log#L54) 已出现 `http.url='/api/gateway/owners/1'`、`method='GET'`、`status='200'` 的观测数据；同类证据在 [第 67 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/api-gateway.log#L67) 和 [第 83 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/api-gateway.log#L83) 再次出现，说明该业务请求并非偶发一次，而是随着多轮流量注入重复发生。

这组证据可以证明：业务请求确实进入了网关，并被系统记录为成功访问。

## 4. 原始日志到标准数据集的转换证据

### 4.1 原始日志目录已落盘

本次真实运行产生的原始日志位于 [raw_logs 目录](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs)。该目录包含以下文件：

- `api-gateway.log`
- `api-gateway.err.log`
- `config-server.log`
- `config-server.err.log`
- `customers-service.log`
- `customers-service.err.log`
- `discovery-server.log`
- `discovery-server.err.log`
- `vets-service.log`
- `vets-service.err.log`
- `visits-service.log`
- `visits-service.err.log`

这说明采集对象是“真实运行时产生的日志文件”，而不是预先放置在仓库中的静态 JSON。

### 4.2 标准 JSON 数据集已从原始日志导出

导出的标准数据集位于 [dataset 目录](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset)，其结构符合当前系统已有的 `sessions/logs/diagnoses/repairs` 四类数据组织方式。

以 API Gateway 对应的会话为例：

1. [petclinic-bench-001.json](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/sessions/petclinic-bench-001.json#L2) 记录 `session_id` 为 `petclinic-bench-001`。
2. [同文件第 3 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/sessions/petclinic-bench-001.json#L3) 记录 `status` 为 `completed`。
3. [同文件第 6 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/sessions/petclinic-bench-001.json#L6) 记录场景名为 `Spring Petclinic - api-gateway`。
4. 对应的日志文件 [petclinic-bench-001.json](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/logs/petclinic-bench-001.json#L22) 与 [第 23 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/logs/petclinic-bench-001.json#L23) 明确保存了 `service: api-gateway` 和 `source_file: api-gateway.log`，证明标准数据集中的记录可追溯回原始日志来源。

这意味着：转换过程没有割裂原始日志与结构化数据之间的对应关系，后续论文或系统评估中可以直接说明“结构化数据保留了原始日志来源信息”。

## 5. 关于“为什么导出了 10 个会话”的说明

本次总摘要 [manifest.json 第 7 行](data/benchmark_suite_real/manifest.json#L7) 显示共导出 10 个会话。其原因不是额外构造了 10 个业务场景，而是：

1. 脚本按单文件方式导出真实日志。
2. `raw_logs` 目录下除主 `.log` 文件外，还存在若干非空 `*.err.log` 文件。
3. 这些非空错误日志也被识别为独立输入，并转换成独立会话。

例如：

- [petclinic-bench-002.json](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/sessions/petclinic-bench-002.json#L6) 的场景名为 `Spring Petclinic - api-gateway.err`。
- [petclinic-bench-010.json](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/sessions/petclinic-bench-010.json#L6) 的场景名为 `Spring Petclinic - visits-service.err`。

因此，“10 个会话”应理解为“本次真实运行中 10 份非空日志输入被成功标准化导出”，而不应误读为“系统人为伪造了 10 个独立故障实验”。

## 6. 可直接用于报告的结论表述

可在论文或项目报告中直接采用如下表述：

> 为验证系统对真实微服务日志的处理能力，实验在本地真实启动 Spring Petclinic Microservices，包括 Config Server、Discovery Server、Customers Service、Visits Service、Vets Service 和 API Gateway 六个核心服务。原始启动日志分别记录了各服务的端口监听和启动完成信息，例如 Config Server 在 [config-server.log](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/config-server.log#L19) 至 [第 20 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/config-server.log#L20) 完成 8888 端口监听并启动完成，API Gateway 在 [api-gateway.log](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/api-gateway.log#L51) 至 [第 53 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/api-gateway.log#L53) 完成 8080 端口监听与应用启动。随后系统自动执行 3 轮真实探活与业务请求，其中对 `/api/gateway/owners/1` 的访问在总摘要 [manifest.json](data/benchmark_suite_real/manifest.json#L34) 至 [第 35 行](data/benchmark_suite_real/manifest.json#L35) 记录为 HTTP 200，并在原始网关日志 [api-gateway.log](data/benchmark_suite_real/petclinic_runs/20260424-165457/raw_logs/api-gateway.log#L54) 中留下对应观测记录。所有原始日志最终被转换为标准 JSON 数据集，导出结果位于 [dataset 目录](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset)，其中结构化日志条目仍保留了 `source_file` 字段，可追溯到原始日志文件，例如 [petclinic-bench-001.json](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/logs/petclinic-bench-001.json#L22) 至 [第 23 行](data/benchmark_suite_real/petclinic_runs/20260424-165457/dataset/logs/petclinic-bench-001.json#L23)。这表明本文实验所用日志数据来源于真实系统运行过程，而非离线伪造样本。

## 7. 结论

结合服务启动日志、真实 HTTP 请求返回结果、原始日志目录、标准数据集目录以及结构化数据中的来源字段，可以得出明确结论：

1. 本次数据由真实运行 Spring Petclinic Microservices 产生。
2. 本次运行包含真实探活与业务流量，而非仅启动服务。
3. 当前导出的 JSON 数据集与原始日志之间具备可追溯关系。
4. 这批数据可作为论文、报告或系统评测中的“真实运行日志样本”使用。