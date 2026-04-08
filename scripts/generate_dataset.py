"""
离线数据生成脚本

生成标准 JSON 数据集，供导入脚本写入 MySQL → Redis。

数据流：
  生成数据（离线）→ JSON 文件（标准数据集）→ 导入脚本
  → MySQL（持久化）→ Redis（缓存）→ Agent 系统运行 / UI 展示

用法：
  python scripts/generate_dataset.py [--count 5] [--output data/dataset]

生成结构：
  data/dataset/
  ├── sessions/
  │   ├── demo-001.json
  │   └── ...
  ├── logs/
  │   ├── demo-001.json
  │   └── ...
  ├── diagnoses/
  │   ├── demo-001.json
  │   └── ...
  └── repairs/
      ├── demo-001.json
      └── ...
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

# 确保项目根目录在 sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


# ------------------------------------------------------------------ #
#  日志模板库
# ------------------------------------------------------------------ #

LOG_SCENARIOS = [
    {
        "name": "数据库连接 + 内存溢出",
        "logs": [
            "2024-03-15 10:00:01 INFO [app-server] Application started successfully on port 8080",
            "2024-03-15 10:05:12 INFO [app-server] Incoming request: GET /api/health",
            "2024-03-15 10:10:30 WARNING [db-pool] Connection pool usage at 90%",
            "2024-03-15 10:15:45 ERROR [app-server] Connection refused: Unable to connect to database at 10.0.1.50:3306",
            "2024-03-15 10:15:46 ERROR [app-server] java.sql.SQLException: Connection timed out",
            "2024-03-15 10:20:00 ERROR [worker-2] OutOfMemoryError: Java heap space",
            "2024-03-15 10:20:01 CRITICAL [monitor] System memory usage exceeded 95%",
            "2024-03-15 10:25:00 ERROR [app-server] Request timeout after 30000ms for /api/orders",
            "2024-03-15 10:30:00 CRITICAL [process-monitor] Worker process killed by OOM Killer (PID: 54321)",
        ],
    },
    {
        "name": "磁盘满 + 文件缺失",
        "logs": [
            "2024-04-01 14:00:00 INFO [web-server] Server listening on 0.0.0.0:443",
            "2024-04-01 14:05:00 WARNING [disk-monitor] Disk usage at 88% on /data partition",
            "2024-04-01 14:10:00 WARNING [disk-monitor] Disk usage at 93% on /data partition",
            "2024-04-01 14:15:00 ERROR [disk-monitor] disk full: No space left on device",
            "2024-04-01 14:15:30 ERROR [logger] Failed to write log: ENOSPC",
            "2024-04-01 14:20:00 ERROR [config-loader] FileNotFoundError: No such file or directory: '/etc/app/config.yml'",
            "2024-04-01 14:25:00 ERROR [backup-agent] Cannot create backup: disk full",
            "2024-04-01 14:30:00 CRITICAL [monitor] System degraded: multiple services affected",
        ],
    },
    {
        "name": "认证失败 + 网络故障",
        "logs": [
            "2024-05-20 09:00:00 INFO [gateway] API Gateway started",
            "2024-05-20 09:10:00 ERROR [auth-service] authentication failed for user admin: token expired",
            "2024-05-20 09:10:05 ERROR [auth-service] authentication failed for user operator: invalid credentials",
            "2024-05-20 09:15:00 WARNING [auth-service] Multiple failed login attempts detected",
            "2024-05-20 09:20:00 ERROR [api-proxy] Connection refused: upstream service at 10.0.2.100:8080",
            "2024-05-20 09:20:01 ERROR [api-proxy] Connection reset by peer",
            "2024-05-20 09:25:00 ERROR [gateway] 503 Service Unavailable for /api/users",
            "2024-05-20 09:30:00 CRITICAL [monitor] Service health check failed: auth-service unreachable",
        ],
    },
    {
        "name": "CPU 过载 + 超时",
        "logs": [
            "2024-06-10 08:00:00 INFO [scheduler] Batch job scheduler started",
            "2024-06-10 08:30:00 WARNING [monitor] CPU usage at 85% on worker-node-01",
            "2024-06-10 09:00:00 ERROR [monitor] CPU usage at 98% on worker-node-01 - high cpu load detected",
            "2024-06-10 09:05:00 ERROR [api-server] Request timeout after 60000ms for /api/reports/generate",
            "2024-06-10 09:05:30 ERROR [api-server] Request timeout after 60000ms for /api/analytics",
            "2024-06-10 09:10:00 WARNING [scheduler] Job execution delayed: queue backlog 150 tasks",
            "2024-06-10 09:15:00 ERROR [worker-1] Task processing failed: timeout after 120s",
            "2024-06-10 09:20:00 CRITICAL [monitor] Load average exceeded threshold: 32.5 (limit: 16)",
        ],
    },
    {
        "name": "代码异常 + 数据库死锁",
        "logs": [
            "2024-07-05 16:00:00 INFO [app-server] Processing batch update request",
            "2024-07-05 16:05:00 ERROR [app-server] NullPointerException at com.app.service.OrderService.process(OrderService.java:142)",
            "2024-07-05 16:05:01 ERROR [app-server] TypeError: Cannot read property 'id' of undefined",
            "2024-07-05 16:10:00 ERROR [db-connector] deadlock detected: transaction 12345 waiting for lock held by transaction 12346",
            "2024-07-05 16:10:05 ERROR [db-connector] lock wait timeout exceeded; try restarting transaction",
            "2024-07-05 16:15:00 WARNING [db-pool] Connection pool exhausted, 10 threads waiting",
            "2024-07-05 16:20:00 ERROR [app-server] 500 Internal Server Error for POST /api/orders/batch",
            "2024-07-05 16:25:00 CRITICAL [monitor] Multiple service errors detected in last 30 minutes",
        ],
    },
    {
        "name": "进程崩溃 + 磁盘告警",
        "logs": [
            "2024-08-12 02:00:00 INFO [cron] Nightly maintenance job started",
            "2024-08-12 02:10:00 WARNING [disk-monitor] Disk usage at 87% on /var/log",
            "2024-08-12 02:15:00 ERROR [worker-5] Segmentation fault (core dumped)",
            "2024-08-12 02:15:01 CRITICAL [process-monitor] Worker process killed by OOM Killer (PID: 67890)",
            "2024-08-12 02:20:00 ERROR [cron] Maintenance job failed: child process exited with signal 11",
            "2024-08-12 02:25:00 WARNING [disk-monitor] Disk usage at 91% on /var/log",
            "2024-08-12 02:30:00 ERROR [log-rotator] Failed to rotate logs: permission denied",
            "2024-08-12 02:35:00 CRITICAL [monitor] System stability degraded: 2 processes crashed in 20 minutes",
        ],
    },
    {
        "name": "健康系统 - 无故障",
        "logs": [
            "2024-09-01 06:00:00 INFO [app-server] Application started successfully on port 8080",
            "2024-09-01 06:00:05 INFO [db-connector] Database connection pool initialized (min=5, max=20)",
            "2024-09-01 06:01:00 INFO [cache] Redis connection established",
            "2024-09-01 06:05:00 INFO [scheduler] Scheduled tasks loaded: 12 active jobs",
            "2024-09-01 06:10:00 INFO [app-server] Incoming request: GET /api/health → 200 OK",
            "2024-09-01 06:15:00 INFO [app-server] Incoming request: POST /api/data → 201 Created",
            "2024-09-01 06:20:00 INFO [monitor] System health check: all services healthy",
        ],
    },
]


def _generate_session_id(index: int) -> str:
    """生成场景友好的 session_id"""
    return f"demo-{index:03d}"


def _run_offline_diagnosis(raw_logs: str, session_id: str) -> dict:
    """离线执行诊断逻辑（不启动工作流，直接调用 Agent 内部函数）"""
    from src.app.agents.log_collector import _parse_raw_logs, _build_summary
    from src.app.agents.diagnosis import _match_faults, _assess_health
    from src.app.agents.repair import _generate_suggestions

    # 1. 日志采集
    entries = _parse_raw_logs(raw_logs)
    summary = _build_summary(entries)
    log_summary = summary.model_dump()

    # 2. 故障诊断
    faults = _match_faults(log_summary)
    overall_health, risk_level = _assess_health(faults, log_summary)

    if faults:
        summary_parts = [f"发现 {len(faults)} 个故障:"]
        for i, f in enumerate(faults, 1):
            summary_parts.append(f"  {i}. [{f.severity.upper()}] {f.fault_type} - {f.affected_component}")
        summary_text = "\n".join(summary_parts)
    else:
        summary_text = "未发现明显故障，系统运行正常。"

    from src.app.models import DiagnosisResult
    diag_result = DiagnosisResult(
        faults=faults,
        overall_health=overall_health,
        risk_level=risk_level,
        summary=summary_text,
    )
    diagnosis_result = diag_result.model_dump()

    # 3. 修复建议
    suggestion = _generate_suggestions(diagnosis_result)
    repair_suggestion = suggestion.model_dump()

    return {
        "log_summary": log_summary,
        "diagnosis_result": diagnosis_result,
        "repair_suggestion": repair_suggestion,
    }


def generate_dataset(count: int, output_dir: Path) -> None:
    """生成标准 JSON 数据集"""
    dirs = {
        "sessions": output_dir / "sessions",
        "logs": output_dir / "logs",
        "diagnoses": output_dir / "diagnoses",
        "repairs": output_dir / "repairs",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)

    generated = 0
    scenario_idx = 0

    for i in range(1, count + 1):
        scenario = LOG_SCENARIOS[scenario_idx % len(LOG_SCENARIOS)]
        scenario_idx += 1

        session_id = _generate_session_id(i)
        raw_logs = "\n".join(scenario["logs"])
        now = datetime.now().isoformat()

        print(f"  [{i}/{count}] 生成 {session_id} ({scenario['name']}) ...")

        # 离线执行全流程诊断
        results = _run_offline_diagnosis(raw_logs, session_id)

        # 1. 会话文件
        session_data = {
            "session_id": session_id,
            "status": "completed",
            "created_at": now,
            "updated_at": now,
            "scenario": scenario["name"],
            "log_summary": results["log_summary"],
            "diagnosis_result": results["diagnosis_result"],
            "repair_suggestion": results["repair_suggestion"],
        }
        _write_json(dirs["sessions"] / f"{session_id}.json", session_data)

        # 2. 日志文件
        log_data = {
            "session_id": session_id,
            "raw_text": raw_logs,
            "summary": results["log_summary"],
            "collected_at": now,
        }
        _write_json(dirs["logs"] / f"{session_id}.json", log_data)

        # 3. 诊断文件
        diag_data = {
            "session_id": session_id,
            "diagnosis": results["diagnosis_result"],
            "diagnosed_at": now,
        }
        _write_json(dirs["diagnoses"] / f"{session_id}.json", diag_data)

        # 4. 修复文件
        repair_data = {
            "session_id": session_id,
            "suggestion": results["repair_suggestion"],
            "generated_at": now,
        }
        _write_json(dirs["repairs"] / f"{session_id}.json", repair_data)

        generated += 1

    print(f"\n✅ 数据生成完成！共 {generated} 条数据集，目录: {output_dir}")


def _write_json(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description="离线生成标准 JSON 数据集")
    parser.add_argument("--count", type=int, default=7, help="生成数据条数（默认 7）")
    parser.add_argument(
        "--output",
        type=str,
        default=str(PROJECT_ROOT / "data" / "dataset"),
        help="输出目录",
    )
    args = parser.parse_args()

    output_dir = Path(args.output)
    print(f"📦 开始生成 {args.count} 条标准数据集 → {output_dir}")
    generate_dataset(args.count, output_dir)


if __name__ == "__main__":
    main()
