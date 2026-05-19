# LangGraph 多Agent系统记忆防篡改机制架构图

下面两张图可直接用于论文、答辩 PPT 或文档说明。

## 图1 系统分层架构图

```mermaid
flowchart TB
    subgraph L1[应用与协作层]
        A1[多Agent工作流]
        A2[StateGraph / 节点编排]
        A3[共享状态 State]
    end

    subgraph L2[LangGraph原生记忆层]
        B1[Checkpoint]
        B2[InMemorySaver]
        B3[channel_values / writes / metadata]
    end

    subgraph L3[安全适配层 论文核心操作层]
        C1[SafeMemorySaver]
        C2[写入拦截 put]
        C3[读取校验 get_tuple]
        C4[遍历校验 list]
    end

    subgraph L4[防篡改核心算法层 论文算法实现层]
        D1[DeterministicSerializer\n确定性序列化]
        D2[HashComputer\nSHA-256 内容哈希]
        D3[HMAC 签名认证]
        D4[Chain Hash\n链式哈希抗回滚]
        D5[AccessController\nRBAC 访问控制]
        D6[ThreadSafeLockManager\n线程粒度并发控制]
        D7[SecurityLogger\n结构化审计日志]
        D8[TamperProofEngine\n统一校验引擎]
    end

    subgraph L5[存储与观测层]
        E1[Memory Backend / 持久化存储]
        E2[logs/tamper_events.jsonl]
        E3[Monitoring / Benchmark / Tests]
    end

    A1 --> A2 --> A3 --> B1 --> B2 --> B3
    B2 --> C1
    C1 --> C2
    C1 --> C3
    C1 --> C4

    C2 --> D8
    C3 --> D8
    C4 --> D8

    D8 --> D1
    D8 --> D2
    D8 --> D3
    D8 --> D4
    C1 --> D5
    C1 --> D6
    C1 --> D7

    C2 --> E1
    C3 --> E1
    C4 --> E1
    D7 --> E2
    C1 --> E3

    classDef focus fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111827;
    classDef core fill:#bfdbfe,stroke:#1d4ed8,stroke-width:1.5px,color:#111827;
    classDef store fill:#d1fae5,stroke:#047857,stroke-width:1.5px,color:#111827;

    class C1,C2,C3,C4 focus;
    class D1,D2,D3,D4,D5,D6,D7,D8 core;
    class E1,E2,E3 store;
```

图示说明：

- 你实际操作的关键位置是“安全适配层”，即 SafeMemorySaver 对 LangGraph 原生 InMemorySaver 的扩展。
- 你实现的核心算法位于“防篡改核心算法层”，包括确定性序列化、SHA-256、HMAC、链式哈希、RBAC、并发锁和审计日志。
- 上层多Agent工作流和 StateGraph 没有被重写，说明方案属于“适配增强”，不是“框架侵入式改造”。

## 图2 记忆写入与读取安全流程图

```mermaid
flowchart LR
    U[Agent / Workflow Request] --> V[SafeMemorySaver]

    subgraph WRITE[写入路径 put]
        W1[权限检查]
        W2[确定性序列化]
        W3[计算 data_hash]
        W4[计算 hmac_sig]
        W5[计算 chain_hash]
        W6[写锁保护]
        W7[写入 checkpoint + metadata]
        W8[记录 CHECKPOINT_WRITE]
    end

    subgraph READ[读取路径 get_tuple]
        R1[权限检查]
        R2[读锁保护]
        R3[加载 checkpoint]
        R4[重算 data_hash]
        R5[验证 hmac_sig]
        R6[验证 chain_hash]
        R7{校验通过?}
        R8[返回可信状态]
        R9[抛出异常并记录 TAMPER_DETECTED]
    end

    U --> W1 --> W2 --> W3 --> W4 --> W5 --> W6 --> W7 --> W8
    U --> R1 --> R2 --> R3 --> R4 --> R5 --> R6 --> R7
    R7 -->|是| R8
    R7 -->|否| R9

    classDef write fill:#fef3c7,stroke:#b45309,stroke-width:1.5px,color:#111827;
    classDef read fill:#dbeafe,stroke:#1d4ed8,stroke-width:1.5px,color:#111827;
    classDef fail fill:#fecaca,stroke:#b91c1c,stroke-width:1.5px,color:#111827;

    class W1,W2,W3,W4,W5,W6,W7,W8 write;
    class R1,R2,R3,R4,R5,R6,R7,R8 read;
    class R9 fail;
```

图示说明：

- 写入阶段的核心新增操作是权限检查、哈希计算、HMAC 认证、链式哈希和写锁保护。
- 读取阶段的核心新增操作是内容重算与完整性验证，而不是直接信任底层恢复结果。
- 这张图适合解释“当前算法是如何嵌入读写链路中工作的”。

## 答辩时可直接使用的口头说明

本研究没有直接修改多Agent编排层，而是在 LangGraph 原生记忆层之下、存储层之上增加了一层安全适配层。该层以 SafeMemorySaver 为入口，在写入时计算确定性摘要、HMAC 和链式哈希，在读取时执行完整性验证，在访问前执行 RBAC 权限控制，并通过线程粒度锁保证多Agent并发一致性。因此，本文算法的落点不是业务节点本身，而是共享记忆的运行时读写边界。

## 图3 与代码文件对应的实现架构图

```mermaid
flowchart TB
    subgraph APP[工作流与框架入口]
        A1[LangGraph Workflow / StateGraph]
        A2[langgraph.checkpoint.memory.InMemorySaver]
    end

    subgraph ADAPTER[src/core 适配与增强]
        B1[src/core/safe_memory_saver.py\n安全记忆适配入口]
        B2[src/core/access_control.py\nRBAC 权限控制]
        B3[src/core/concurrency.py\n线程粒度读写锁]
        B4[src/core/security_utils.py\n安全审计日志]
    end

    subgraph ENGINE[src/tamper_proof 防篡改核心]
        C1[src/tamper_proof/serializer.py\n确定性序列化 + SHA-256 + HMAC]
        C2[src/tamper_proof/core.py\nTamperProofEngine]
        C3[src/tamper_proof/logger.py\nTamperLogger]
        C4[src/tamper_proof/exceptions.py\n篡改异常定义]
        C5[src/tamper_proof/types.py\nHashableData / TamperEvent]
    end

    subgraph OBS[观测与验证]
        D1[src/monitoring.py\n监控指标]
        D2[tests/test_security_enhancement.py\n功能与集成验证]
        D3[tests/test_security_benchmark.py\n性能验证]
        D4[scripts/benchmark_security_performance.py\nBenchmark 报告生成]
        D5[logs/tamper_events.jsonl\n篡改事件日志]
    end

    A1 --> B1
    A2 --> B1

    B1 --> B2
    B1 --> B3
    B1 --> B4
    B1 --> C1
    B1 --> C2
    B1 --> D1

    C2 --> C1
    C2 --> C3
    C2 --> C4
    C2 --> C5
    B4 --> C3
    B4 --> D5

    D2 --> B1
    D2 --> C2
    D3 --> B1
    D4 --> B1

    classDef entry fill:#e0f2fe,stroke:#0369a1,stroke-width:1.5px,color:#111827;
    classDef adapt fill:#fde68a,stroke:#b45309,stroke-width:1.5px,color:#111827;
    classDef core fill:#c7d2fe,stroke:#4338ca,stroke-width:1.5px,color:#111827;
    classDef verify fill:#d1fae5,stroke:#047857,stroke-width:1.5px,color:#111827;

    class A1,A2 entry;
    class B1,B2,B3,B4 adapt;
    class C1,C2,C3,C4,C5 core;
    class D1,D2,D3,D4,D5 verify;
```

图示说明：

- 这张图不再强调概念分层，而是直接对应仓库中的关键代码文件。
- 最核心的入口文件是 src/core/safe_memory_saver.py，它把访问控制、并发控制、日志审计和防篡改算法接到 LangGraph 的记忆读写路径上。
- src/tamper_proof/serializer.py 与 src/tamper_proof/core.py 是算法实现核心；src/core/access_control.py、src/core/concurrency.py 和 src/core/security_utils.py 是安全增强的配套支撑模块。
- tests 和 benchmark 脚本不属于运行时架构的一部分，但在论文答辩时很适合放进图里，用于说明“这些实现已经被验证”。

## 答辩时可直接使用的口头说明（代码对应版）

如果从代码实现角度看，本文工作的主入口是 src/core/safe_memory_saver.py。它向上对接 LangGraph 的 StateGraph 和 InMemorySaver，向下调用 src/tamper_proof/serializer.py 与 src/tamper_proof/core.py 完成确定性序列化、哈希、HMAC 和链式哈希计算，同时调用 src/core/access_control.py、src/core/concurrency.py 和 src/core/security_utils.py 完成权限控制、并发一致性和审计日志。因此，这一方案是围绕 SafeMemorySaver 展开的安全增强实现，而不是分散在多个业务节点中的零散修改。

## 图4 论文答辩版分层系统架构图（仿经典系统架构图样式）

```mermaid
flowchart TB

    subgraph P1[展现层]
        direction TB
        P1A[多Agent工作流]
        P1B[图编排]
        P1C[共享状态]
        P1D[记忆调用入口]
    end

    subgraph P2[框架接入层]
        direction TB
        P2A[LangGraph运行时]
        P2B[原生记忆组件 InMemorySaver]
        P2C[运行配置]
        P2D[检查点与元数据]
    end

    subgraph P3[安全服务层]
        direction TB

        subgraph P31[安全适配与治理]
            direction TB
            P31A[src/core/safe_memory_saver.py]
            P31B[权限控制]
            P31C[并发控制]
            P31D[安全审计]
        end

        subgraph P32[防篡改算法核心]
            direction TB
            P32A[确定性序列化]
            P32B[内容哈希]
            P32C[HMAC 认证]
            P32D[链式哈希抗回滚]
            P32E[统一校验引擎]
            P32F[异常处理]
        end

        subgraph P33[监控与验证支撑]
            direction TB
            P33A[运行监控]
            P33B[功能验证]
            P33C[性能验证]
            P33D[基准报告]
        end
    end

    subgraph P4[数据与证据层]
        direction TB
        P4A[检查点存储]
        P4B[篡改事件日志]
        P4C[基准数据集]
        P4D[实验与论文证据]
    end

    P1D --> P2A
    P2B --> P31A
    P31A --> P32E
    P31A --> P31B
    P31A --> P31C
    P31A --> P31D
    P32E --> P32A
    P32E --> P32B
    P32E --> P32C
    P32E --> P32D
    P31A --> P33A
    P31A --> P4A
    P31D --> P4B
    P33D --> P4C
    P33B --> P4D

    classDef layerTop fill:#22c55e,stroke:#166534,stroke-width:2px,color:#052e16;
    classDef layerMid fill:#67e8f9,stroke:#0f766e,stroke-width:2px,color:#083344;
    classDef layerSvc fill:#8b5cf6,stroke:#5b21b6,stroke-width:2px,color:#ffffff;
    classDef layerData fill:#fb923c,stroke:#c2410c,stroke-width:2px,color:#431407;

    classDef blockGreen fill:#86efac,stroke:#15803d,stroke-width:1.5px,color:#052e16;
    classDef blockCyan fill:#a5f3fc,stroke:#0891b2,stroke-width:1.5px,color:#083344;
    classDef blockYellow fill:#fde68a,stroke:#d97706,stroke-width:1.5px,color:#451a03;
    classDef blockBlue fill:#bfdbfe,stroke:#2563eb,stroke-width:1.5px,color:#172554;
    classDef blockMint fill:#a7f3d0,stroke:#059669,stroke-width:1.5px,color:#022c22;
    classDef blockOrange fill:#fdba74,stroke:#ea580c,stroke-width:1.5px,color:#431407;

    class P1A,P1B,P1C,P1D blockGreen;
    class P2A,P2B,P2C,P2D blockCyan;
    class P31A,P31B,P31C,P31D blockYellow;
    class P32A,P32B,P32C,P32D,P32E,P32F blockBlue;
    class P33A,P33B,P33C,P33D blockMint;
    class P4A,P4B,P4C,P4D blockOrange;
```

图示说明：

- 这张图已改为纵向布局，更适合论文页面与答辩页竖向展示。
- 标签尽量改成中文短语，只保留少数关键文件名，用于说明代码落点。
- 箭头只保留层间主链路和少量关键依赖，重点突出“框架接入层 -> 安全服务层 -> 数据与证据层”的主方向。

## 答辩时可直接使用的口头说明（分层架构图版）

从分层角度看，本文在 LangGraph 原有工作流与 checkpoint 机制之下，增加了一层安全服务层。该层不是业务逻辑层，而是围绕共享记忆运行边界构建的安全增强层。其中，src/core/safe_memory_saver.py 负责把安全机制接入 LangGraph 读写路径；src/tamper_proof/serializer.py 和 src/tamper_proof/core.py 负责确定性序列化、哈希、HMAC 和链式哈希等算法实现；src/core/access_control.py、src/core/concurrency.py 和 src/core/security_utils.py 则分别负责权限控制、并发一致性和审计日志。这样，系统上层工作流保持不变，而底层共享记忆获得了可信保护能力。

---

## 图5 确定性序列化：语义等价对象到稳定表示的映射

```mermaid
flowchart TB
    subgraph INPUT["　　　　　　　语义等价对象（多输入）　　　　　　　"]
        direction LR
        I1["对象 A\n{ 'b': 2, 'a': 1 }\n字段顺序不同"]
        I2["对象 B\n{ 'a': 1, 'b': 2 }\n字段顺序不同"]
        I3["对象 C\n{ datetime / float /\nDecimal / UUID }\n表示形式不同"]
    end

    ARROW["↓　　统一映射　　↓"]

    subgraph NORM["标准化处理流程"]
        direction LR
        N1["字典键\n排序"]
        N2["浮点数\n精度统一"]
        N3["集合转\n有序序列"]
        N4["时间 / Decimal /\nUUID 标准化表示"]
    end

    subgraph OUTPUT["　　　　稳定字节序列（确定性输出）　　　　"]
        O1["唯一字节表示　B = S(M)\nUTF-8 编码 JSON 序列化\n相同语义 → 相同哈希输入"]
    end

    INPUT --> ARROW
    ARROW --> NORM
    NORM --> OUTPUT

    style INPUT fill:#dbeafe,stroke:#3b82f6,stroke-width:2px,color:#1e3a5f
    style ARROW fill:#f0f9ff,stroke:#7dd3fc,stroke-width:1px,color:#0369a1
    style NORM fill:#cffafe,stroke:#06b6d4,stroke-width:2px,color:#164e63
    style OUTPUT fill:#1e40af,stroke:#1d4ed8,stroke-width:3px,color:#ffffff
    style I1 fill:#eff6ff,stroke:#93c5fd,stroke-width:1px,color:#1e3a5f
    style I2 fill:#eff6ff,stroke:#93c5fd,stroke-width:1px,color:#1e3a5f
    style I3 fill:#eff6ff,stroke:#93c5fd,stroke-width:1px,color:#1e3a5f
    style N1 fill:#e0f2fe,stroke:#38bdf8,stroke-width:1px,color:#0c4a6e
    style N2 fill:#e0f2fe,stroke:#38bdf8,stroke-width:1px,color:#0c4a6e
    style N3 fill:#e0f2fe,stroke:#38bdf8,stroke-width:1px,color:#0c4a6e
    style N4 fill:#e0f2fe,stroke:#38bdf8,stroke-width:1px,color:#0c4a6e
    style O1 fill:#1d4ed8,stroke:#1e40af,stroke-width:1px,color:#ffffff
```

图示说明：

- **第一层（灰蓝）**：展示三类语义等价但表示形式不同的输入对象，强调"多输入"特征。
- **中间节点**：文字注释"统一映射"，明确多输入汇聚为单一处理管道的语义。
- **第二层（青蓝分组框）**：对应 `src/tamper_proof/serializer.py` 中 `DeterministicSerializer._normalize()` 的四类处理逻辑：字典键递归排序、浮点精度截断（`round(..., 10)`）、集合转排序列表、`datetime`/`Decimal`/`UUID` 转 ISO/字符串规范形式。
- **第三层（深蓝）**：经过全部标准化后，`json.dumps(..., sort_keys=True, ensure_ascii=False).encode('utf-8')` 输出唯一字节序列，作为 SHA-256 哈希的稳定输入。
- 该图说明了"确定性"的核心保证：无论对象字段顺序或内部类型表示如何变化，只要语义相同，最终字节序列 `B = S(M)` 就唯一确定，从而保证哈希值不变、篡改可被检测。