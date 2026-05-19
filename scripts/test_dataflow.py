"""
正式回归测试脚本

默认面向 benchmark 数据集，验证完整数据流：
  benchmark dataset -> import_dataset -> MySQL -> Redis(可选) -> file_store/workflow

覆盖内容：
  1. benchmark 数据集目录与实体文件完整性
  2. benchmark manifest 约束
  3. 数据导入结果
  4. file_store 读回验证
  5. Redis 可用时的 cache-aside / write-through 验证
  6. 写入/删除回归
  7. Agent 工作流回归
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.import_data import import_dataset
from src.app import file_store
from src.app.workflow import run_diagnosis
from src.storage import SyncStorageBackend


@dataclass
class RegressionStats:
    passed: int = 0
    failed: int = 0
    skipped: int = 0


class Reporter:
    def __init__(self) -> None:
        self.stats = RegressionStats()

    def section(self, title: str) -> None:
        print()
        print("=" * 72)
        print(title)
        print("=" * 72)

    def check(self, name: str, condition: bool, detail: str = "") -> None:
        if condition:
            self.stats.passed += 1
            print(f"  PASS {name}")
            return
        self.stats.failed += 1
        suffix = f" - {detail}" if detail else ""
        print(f"  FAIL {name}{suffix}")

    def skip(self, name: str, detail: str = "") -> None:
        self.stats.skipped += 1
        suffix = f" - {detail}" if detail else ""
        print(f"  SKIP {name}{suffix}")

    def summary(self) -> int:
        total = self.stats.passed + self.stats.failed + self.stats.skipped
        print()
        print("=" * 72)
        print(
            f"回归结果: PASS={self.stats.passed} FAIL={self.stats.failed} "
            f"SKIP={self.stats.skipped} TOTAL={total}"
        )
        print("=" * 72)
        return self.stats.failed


def read_json(path: Path) -> Optional[dict[str, Any]]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def resolve_dataset_dir(dataset_dir: Optional[str], benchmark_root: Path) -> Path:
    if dataset_dir:
        return Path(dataset_dir).resolve()

    root_manifest = read_json(benchmark_root / "manifest.json") or {}
    manifest_dataset = root_manifest.get("petclinic", {}).get("dataset_dir")
    if manifest_dataset:
        return Path(manifest_dataset).resolve()

    run_datasets = sorted((benchmark_root / "petclinic_runs").glob("*/dataset"))
    if run_datasets:
        return run_datasets[-1].resolve()

    fallback = PROJECT_ROOT / "data" / "dataset"
    return fallback.resolve()


def collect_session_ids(dataset_dir: Path) -> list[str]:
    sessions_dir = dataset_dir / "sessions"
    return sorted(path.stem for path in sessions_dir.glob("*.json"))


def resolve_traffic_summary_path(benchmark_root: Path, petclinic_manifest: dict[str, Any]) -> Optional[Path]:
    explicit = petclinic_manifest.get("traffic_summary_path")
    if explicit:
        path = Path(explicit)
        if path.exists():
            return path

    candidates = sorted((benchmark_root / "petclinic_runs").glob("*/traffic_dataset/traffic_summary.json"))
    if candidates:
        return candidates[-1].resolve()
    return None


def validate_dataset_layout(reporter: Reporter, dataset_dir: Path) -> list[str]:
    reporter.section("测试 1: benchmark 数据集布局")

    reporter.check("dataset 根目录存在", dataset_dir.exists(), str(dataset_dir))

    required_dirs = {
        "sessions": dataset_dir / "sessions",
        "logs": dataset_dir / "logs",
        "diagnoses": dataset_dir / "diagnoses",
        "repairs": dataset_dir / "repairs",
    }
    for name, path in required_dirs.items():
        reporter.check(f"{name} 目录存在", path.exists(), str(path))

    session_ids = collect_session_ids(dataset_dir)
    reporter.check("存在 benchmark session 文件", bool(session_ids), f"实际: {len(session_ids)}")

    for session_id in session_ids:
        session_data = read_json(required_dirs["sessions"] / f"{session_id}.json") or {}
        log_data = read_json(required_dirs["logs"] / f"{session_id}.json") or {}
        diagnosis_data = read_json(required_dirs["diagnoses"] / f"{session_id}.json") or {}
        repair_data = read_json(required_dirs["repairs"] / f"{session_id}.json") or {}

        reporter.check(
            f"{session_id} session_id 对齐",
            session_data.get("session_id") == session_id,
            f"实际: {session_data.get('session_id')}",
        )
        reporter.check(f"{session_id} 日志文件存在", bool(log_data), "logs json 缺失或无法解析")
        reporter.check(
            f"{session_id} 诊断文件存在",
            bool(diagnosis_data),
            "diagnoses json 缺失或无法解析",
        )
        reporter.check(
            f"{session_id} 修复文件存在",
            bool(repair_data),
            "repairs json 缺失或无法解析",
        )

    return session_ids


def validate_benchmark_manifests(
    reporter: Reporter,
    benchmark_root: Path,
    dataset_dir: Path,
    session_ids: list[str],
) -> None:
    reporter.section("测试 2: benchmark manifest 约束")

    root_manifest_path = benchmark_root / "manifest.json"
    root_manifest = read_json(root_manifest_path)
    if root_manifest is None:
        reporter.skip("顶层 manifest 校验", f"缺少 {root_manifest_path}")
    else:
        petclinic = root_manifest.get("petclinic", {})
        reporter.check("petclinic 状态有效", petclinic.get("status") in {"completed", "reused"})
        manifest_dataset = petclinic.get("dataset_dir")
        if manifest_dataset:
            reporter.check(
                "manifest dataset_dir 与目标数据集一致",
                Path(manifest_dataset).resolve() == dataset_dir.resolve(),
                f"manifest={manifest_dataset}",
            )
        else:
            reporter.skip("manifest dataset_dir 比对", "manifest 未提供 dataset_dir")
        reporter.check(
            "manifest session 数量匹配",
            petclinic.get("generated_session_count") == len(session_ids),
            f"manifest={petclinic.get('generated_session_count')} actual={len(session_ids)}",
        )
        healthcheck_results = petclinic.get("healthcheck_results") or petclinic.get("traffic_results", [])
        reporter.check("healthcheck_results 非空", bool(healthcheck_results))
        if healthcheck_results:
            reporter.check(
                "healthcheck_results 全部成功",
                all(item.get("ok") for item in healthcheck_results),
                "存在 ok=false 的健康检查记录",
            )

        traffic_summary_path = resolve_traffic_summary_path(benchmark_root, petclinic)
        if traffic_summary_path is None:
            reporter.skip("真实 traffic_dataset 校验", "未找到 traffic_summary.json，需要先重跑真实 benchmark")
        else:
            traffic_summary = read_json(traffic_summary_path) or {}
            groups = traffic_summary.get("groups", [])
            reporter.check("真实流量场景数为 5", len(groups) == 5, f"实际: {len(groups)}")
            scenario_codes = [group.get("scenario", "").split("_")[0] for group in groups]
            reporter.check(
                "真实流量覆盖 D01-D05",
                scenario_codes == ["D01", "D02", "D03", "D04", "D05"],
                f"实际: {scenario_codes}",
            )
            reporter.check(
                "每个真实流量组都有请求",
                all((group.get("total_requests") or 0) > 0 for group in groups),
            )
            reporter.check(
                "真实故障场景允许并包含失败请求",
                any((group.get("fail_count") or 0) > 0 for group in groups),
                "未观察到任何失败请求，当前数据不像真实故障场景",
            )
            reporter.check(
                "每个真实流量组请求数达标",
                all((group.get("total_requests") or 0) >= 100 for group in groups),
            )

    multi_manifest_path = benchmark_root / "multi_agent_tasks" / "manifest.json"
    multi_manifest = read_json(multi_manifest_path)
    if multi_manifest is None:
        reporter.skip("multi-agent manifest 校验", f"缺少 {multi_manifest_path}")
    else:
        groups = multi_manifest.get("groups", [])
        min_memory_count = multi_manifest.get("minimum_required_memory_count", 0)
        group_files = sorted((benchmark_root / "multi_agent_tasks").glob("multi-agent-*.json"))
        reporter.check(
            "multi-agent group_count 匹配文件数",
            multi_manifest.get("group_count") == len(group_files) == len(groups),
            (
                f"manifest={multi_manifest.get('group_count')} "
                f"files={len(group_files)} groups={len(groups)}"
            ),
        )
        for group in groups:
            group_id = group["group_id"]
            group_data = read_json(benchmark_root / "multi_agent_tasks" / f"{group_id}.json") or {}
            dialogue_count = len(group_data.get("collaboration_dialogue", []))
            tool_call_count = len(group_data.get("tool_calls", []))
            memory_count = len(group_data.get("memory_entries", []))
            reporter.check(
                f"{group_id} 对话轮数匹配",
                dialogue_count == group.get("dialogue_turn_count"),
                f"manifest={group.get('dialogue_turn_count')} actual={dialogue_count}",
            )
            reporter.check(
                f"{group_id} 工具调用数匹配",
                tool_call_count == group.get("tool_call_count"),
                f"manifest={group.get('tool_call_count')} actual={tool_call_count}",
            )
            reporter.check(
                f"{group_id} memory_count 达标",
                memory_count >= min_memory_count and memory_count == group.get("memory_count"),
                (
                    f"manifest={group.get('memory_count')} actual={memory_count} "
                    f"minimum={min_memory_count}"
                ),
            )

    tamper_manifest_path = benchmark_root / "tamper_scenarios" / "manifest.json"
    tamper_manifest = read_json(tamper_manifest_path)
    if tamper_manifest is None:
        reporter.skip("tamper manifest 校验", f"缺少 {tamper_manifest_path}")
    else:
        scenarios = tamper_manifest.get("scenarios", [])
        scenario_files = sorted((benchmark_root / "tamper_scenarios").glob("tamper-*.json"))
        reporter.check(
            "tamper scenario_count 匹配文件数",
            tamper_manifest.get("scenario_count") == len(scenario_files) == len(scenarios),
            (
                f"manifest={tamper_manifest.get('scenario_count')} "
                f"files={len(scenario_files)} scenarios={len(scenarios)}"
            ),
        )
        for scenario in scenarios:
            scenario_id = scenario["scenario_id"]
            scenario_data = read_json(benchmark_root / "tamper_scenarios" / f"{scenario_id}.json") or {}
            verification_result = scenario_data.get("verification_result", {})
            detection_expectation = scenario_data.get("detection_expectation", {})
            reporter.check(
                f"{scenario_id} 完整性校验失败",
                verification_result.get("is_valid") is False,
            )
            reporter.check(
                f"{scenario_id} 检测预期为失败",
                detection_expectation.get("should_fail_integrity_check") is True,
            )


def validate_import(
    reporter: Reporter,
    backend: SyncStorageBackend,
    dataset_dir: Path,
    expected_session_count: int,
    skip_import: bool,
    warm_cache: bool,
) -> dict[str, int]:
    reporter.section("测试 3: benchmark 数据导入")

    reporter.check("MySQL 持久层可用", backend._mysql.ping())
    redis_available = backend.get_stats().get("redis_available", False)
    reporter.check("Redis 可用状态已识别", isinstance(redis_available, bool))

    if skip_import:
        reporter.skip("执行数据导入", "已指定 --skip-import")
        return {"sessions": 0, "logs": 0, "diagnoses": 0, "repairs": 0, "errors": 0, "cache_warmed": 0}

    stats = import_dataset(dataset_dir, backend, warm_cache=warm_cache)
    reporter.check(
        "导入 sessions 数量正确",
        stats["sessions"] == expected_session_count,
        f"实际: {stats['sessions']}",
    )
    reporter.check(
        "导入 logs 数量正确",
        stats["logs"] == expected_session_count,
        f"实际: {stats['logs']}",
    )
    reporter.check(
        "导入 diagnoses 数量正确",
        stats["diagnoses"] == expected_session_count,
        f"实际: {stats['diagnoses']}",
    )
    reporter.check(
        "导入 repairs 数量正确",
        stats["repairs"] == expected_session_count,
        f"实际: {stats['repairs']}",
    )
    reporter.check("导入错误数为 0", stats["errors"] == 0, f"实际: {stats['errors']}")

    if warm_cache and redis_available:
        reporter.check(
            "缓存预热产生条目",
            stats["cache_warmed"] >= expected_session_count,
            f"实际: {stats['cache_warmed']}",
        )
    elif warm_cache:
        reporter.skip("缓存预热结果校验", "Redis 不可用，允许降级为 MySQL 直读")

    return stats


def validate_storage_readback(
    reporter: Reporter,
    dataset_dir: Path,
    session_ids: list[str],
) -> None:
    reporter.section("测试 4: file_store 读回与内容核对")

    listed_sessions = file_store.list_sessions()
    listed_ids = {item.get("session_id") for item in listed_sessions}
    reporter.check(
        "list_sessions 包含全部 benchmark session",
        set(session_ids).issubset(listed_ids),
        f"缺失: {sorted(set(session_ids) - listed_ids)}",
    )

    for session_id in session_ids:
        source_session = read_json(dataset_dir / "sessions" / f"{session_id}.json") or {}
        source_logs = read_json(dataset_dir / "logs" / f"{session_id}.json") or {}
        source_diagnosis = read_json(dataset_dir / "diagnoses" / f"{session_id}.json") or {}
        source_repair = read_json(dataset_dir / "repairs" / f"{session_id}.json") or {}

        session_data = file_store.load_session(session_id)
        logs_data = file_store.load_logs(session_id)
        diagnosis_data = file_store.load_diagnosis(session_id)
        repair_data = file_store.load_repair(session_id)

        reporter.check(f"{session_id} session 可读取", session_data is not None)
        reporter.check(f"{session_id} logs 可读取", logs_data is not None)
        reporter.check(f"{session_id} diagnosis 可读取", diagnosis_data is not None)
        reporter.check(f"{session_id} repair 可读取", repair_data is not None)

        if session_data is not None:
            reporter.check(
                f"{session_id} scenario 对齐",
                session_data.get("scenario") == source_session.get("scenario"),
                f"实际: {session_data.get('scenario')}",
            )
            reporter.check(
                f"{session_id} status 对齐",
                session_data.get("status") == source_session.get("status"),
                f"实际: {session_data.get('status')}",
            )
            reporter.check(
                f"{session_id} log_summary.total_count 对齐",
                session_data.get("log_summary", {}).get("total_count")
                == source_session.get("log_summary", {}).get("total_count"),
                (
                    f"实际: {session_data.get('log_summary', {}).get('total_count')} "
                    f"源: {source_session.get('log_summary', {}).get('total_count')}"
                ),
            )

        if logs_data is not None:
            reporter.check(
                f"{session_id} raw_text 非空",
                bool(logs_data.get("raw_text")),
            )
            reporter.check(
                f"{session_id} logs.summary.total_count 对齐",
                logs_data.get("summary", {}).get("total_count")
                == source_logs.get("summary", {}).get("total_count"),
                (
                    f"实际: {logs_data.get('summary', {}).get('total_count')} "
                    f"源: {source_logs.get('summary', {}).get('total_count')}"
                ),
            )

        if diagnosis_data is not None:
            reporter.check(
                f"{session_id} risk_level 对齐",
                diagnosis_data.get("diagnosis", {}).get("risk_level")
                == source_diagnosis.get("diagnosis", {}).get("risk_level"),
                (
                    f"实际: {diagnosis_data.get('diagnosis', {}).get('risk_level')} "
                    f"源: {source_diagnosis.get('diagnosis', {}).get('risk_level')}"
                ),
            )

        if repair_data is not None:
            reporter.check(
                f"{session_id} repair session_id 对齐",
                repair_data.get("session_id") == source_repair.get("session_id"),
                f"实际: {repair_data.get('session_id')}",
            )
            reporter.check(
                f"{session_id} repair suggestion 存在",
                bool(repair_data.get("suggestion")),
            )


def validate_cache_behavior(
    reporter: Reporter,
    backend: SyncStorageBackend,
    sample_session_id: str,
    require_redis: bool,
) -> None:
    reporter.section("测试 5: Redis cache-aside / write-through")

    redis_available = backend.get_stats().get("redis_available", False)
    if require_redis:
        reporter.check("Redis 为必需条件", redis_available, "已指定 --require-redis")

    if not redis_available:
        reporter.skip("Redis 缓存路径回归", "Redis 不可用，当前按降级模式执行")
        return

    redis_backend = backend._redis

    reporter.check("session 列表缓存初始为空", redis_backend.load_ops_sessions_list() is None)
    sessions = file_store.list_sessions()
    reporter.check("list_sessions 返回非空", bool(sessions))
    reporter.check("session 列表缓存已回填", redis_backend.load_ops_sessions_list() is not None)

    reporter.check("删除指定会话缓存成功", redis_backend.delete_ops_data(sample_session_id))
    reporter.check(
        "会话缓存已删除",
        redis_backend.load_ops_data("session", sample_session_id) is None,
    )

    reporter.check("load_session 回源成功", file_store.load_session(sample_session_id) is not None)
    reporter.check("load_logs 回源成功", file_store.load_logs(sample_session_id) is not None)
    reporter.check("load_diagnosis 回源成功", file_store.load_diagnosis(sample_session_id) is not None)
    reporter.check("load_repair 回源成功", file_store.load_repair(sample_session_id) is not None)

    reporter.check(
        "session 缓存已回填",
        redis_backend.load_ops_data("session", sample_session_id) is not None,
    )
    reporter.check(
        "logs 缓存已回填",
        redis_backend.load_ops_data("logs", sample_session_id) is not None,
    )
    reporter.check(
        "diagnosis 缓存已回填",
        redis_backend.load_ops_data("diagnosis", sample_session_id) is not None,
    )
    reporter.check(
        "repair 缓存已回填",
        redis_backend.load_ops_data("repair", sample_session_id) is not None,
    )


def validate_write_delete_cycle(reporter: Reporter, backend: SyncStorageBackend) -> None:
    reporter.section("测试 6: 写入/删除回归")

    session_id = f"test-regression-{uuid.uuid4().hex[:8]}"
    session_payload = {
        "session_id": session_id,
        "status": "completed",
        "scenario": "benchmark regression write-through",
        "log_summary": {"total_count": 2, "error_count": 1},
        "diagnosis_result": {"risk_level": "medium", "faults": [{"name": "sample"}]},
        "repair_suggestion": {"summary": "执行回归验证动作", "actions": ["check cache", "check mysql"]},
    }
    logs_payload = {
        "session_id": session_id,
        "raw_text": "2026-04-24 ERROR benchmark regression sample",
        "summary": {"total_count": 1, "error_count": 1, "parsed_logs": []},
    }
    diagnosis_payload = {
        "session_id": session_id,
        "diagnosis": {"risk_level": "medium", "faults": [{"name": "sample"}]},
    }
    repair_payload = {
        "session_id": session_id,
        "suggestion": {"summary": "回归写删测试", "actions": ["cleanup"]},
    }

    reporter.check("save_session 成功", file_store.save_session(session_id, session_payload))
    reporter.check("save_logs 成功", file_store.save_logs(session_id, logs_payload))
    reporter.check("save_diagnosis 成功", file_store.save_diagnosis(session_id, diagnosis_payload))
    reporter.check("save_repair 成功", file_store.save_repair(session_id, repair_payload))

    reporter.check("MySQL session 已写入", backend._mysql.load_ops_session(session_id) is not None)
    reporter.check("MySQL logs 已写入", backend._mysql.load_ops_logs(session_id) is not None)
    reporter.check("MySQL diagnosis 已写入", backend._mysql.load_ops_diagnosis(session_id) is not None)
    reporter.check("MySQL repair 已写入", backend._mysql.load_ops_repair(session_id) is not None)

    if backend.get_stats().get("redis_available", False):
        reporter.check("Redis session 已写入", backend._redis.load_ops_data("session", session_id) is not None)
        reporter.check("Redis logs 已写入", backend._redis.load_ops_data("logs", session_id) is not None)
        reporter.check("Redis diagnosis 已写入", backend._redis.load_ops_data("diagnosis", session_id) is not None)
        reporter.check("Redis repair 已写入", backend._redis.load_ops_data("repair", session_id) is not None)
    else:
        reporter.skip("Redis write-through 校验", "Redis 不可用，当前按降级模式执行")

    reporter.check("delete_session 成功", file_store.delete_session(session_id))
    reporter.check("MySQL session 已删除", backend._mysql.load_ops_session(session_id) is None)
    reporter.check("MySQL logs 已删除", backend._mysql.load_ops_logs(session_id) is None)
    reporter.check("MySQL diagnosis 已删除", backend._mysql.load_ops_diagnosis(session_id) is None)
    reporter.check("MySQL repair 已删除", backend._mysql.load_ops_repair(session_id) is None)

    if backend.get_stats().get("redis_available", False):
        reporter.check("Redis session 已删除", backend._redis.load_ops_data("session", session_id) is None)
        reporter.check("Redis logs 已删除", backend._redis.load_ops_data("logs", session_id) is None)
        reporter.check("Redis diagnosis 已删除", backend._redis.load_ops_data("diagnosis", session_id) is None)
        reporter.check("Redis repair 已删除", backend._redis.load_ops_data("repair", session_id) is None)


def validate_workflow_regression(
    reporter: Reporter,
    backend: SyncStorageBackend,
    dataset_dir: Path,
    sample_session_id: str,
) -> None:
    reporter.section("测试 7: Agent 工作流回归")

    source_logs = read_json(dataset_dir / "logs" / f"{sample_session_id}.json") or {}
    raw_logs = source_logs.get("raw_text", "")
    workflow_session_id = f"test-workflow-{uuid.uuid4().hex[:8]}"

    reporter.check("workflow 原始日志非空", bool(raw_logs))
    reporter.check(
        "预创建 workflow session 成功",
        file_store.save_session(
            workflow_session_id,
            {
                "session_id": workflow_session_id,
                "status": "pending",
                "scenario": "workflow regression",
                "log_summary": {},
                "diagnosis_result": {},
                "repair_suggestion": {},
            },
        ),
    )

    final_state = run_diagnosis(raw_logs, workflow_session_id)
    reporter.check("工作流执行返回状态", final_state is not None)
    reporter.check(
        "工作流状态 completed",
        final_state.get("workflow_status") == "completed",
        f"实际: {final_state.get('workflow_status')}",
    )
    reporter.check("工作流 log_summary 非空", bool(final_state.get("log_summary")))
    reporter.check("工作流 diagnosis_result 非空", bool(final_state.get("diagnosis_result")))
    reporter.check("工作流 repair_suggestion 非空", bool(final_state.get("repair_suggestion")))

    reporter.check("workflow logs 已持久化", file_store.load_logs(workflow_session_id) is not None)
    reporter.check(
        "workflow diagnosis 已持久化",
        file_store.load_diagnosis(workflow_session_id) is not None,
    )
    reporter.check("workflow repair 已持久化", file_store.load_repair(workflow_session_id) is not None)

    if backend.get_stats().get("redis_available", False):
        reporter.check(
            "workflow logs 已缓存",
            backend._redis.load_ops_data("logs", workflow_session_id) is not None,
        )
        reporter.check(
            "workflow diagnosis 已缓存",
            backend._redis.load_ops_data("diagnosis", workflow_session_id) is not None,
        )
        reporter.check(
            "workflow repair 已缓存",
            backend._redis.load_ops_data("repair", workflow_session_id) is not None,
        )
    else:
        reporter.skip("workflow Redis 路径校验", "Redis 不可用，当前按降级模式执行")

    reporter.check("workflow 测试数据清理成功", file_store.delete_session(workflow_session_id))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="benchmark 数据正式回归测试")
    parser.add_argument(
        "--benchmark-root",
        type=str,
        default=str(PROJECT_ROOT / "data" / "benchmark_suite_real"),
        help="benchmark 根目录，默认 data/benchmark_suite_real",
    )
    parser.add_argument(
        "--dataset-dir",
        type=str,
        default=None,
        help="显式指定 dataset 目录；未指定时自动从 benchmark manifest 或最新 petclinic_runs 推断",
    )
    parser.add_argument(
        "--skip-import",
        action="store_true",
        default=False,
        help="跳过导入步骤，仅验证已导入数据",
    )
    parser.add_argument(
        "--no-warm-cache",
        action="store_true",
        default=False,
        help="导入时不主动预热 Redis 缓存",
    )
    parser.add_argument(
        "--require-redis",
        action="store_true",
        default=False,
        help="将 Redis 视为必需条件；不可用时回归失败",
    )
    parser.add_argument(
        "--skip-workflow",
        action="store_true",
        default=False,
        help="跳过 Agent 工作流回归",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    reporter = Reporter()

    benchmark_root = Path(args.benchmark_root).resolve()
    dataset_dir = resolve_dataset_dir(args.dataset_dir, benchmark_root)

    print("benchmark 回归测试配置")
    print(f"  benchmark_root : {benchmark_root}")
    print(f"  dataset_dir    : {dataset_dir}")
    print(f"  skip_import    : {args.skip_import}")
    print(f"  warm_cache     : {not args.no_warm_cache}")
    print(f"  require_redis  : {args.require_redis}")
    print(f"  skip_workflow  : {args.skip_workflow}")

    session_ids = validate_dataset_layout(reporter, dataset_dir)
    validate_benchmark_manifests(reporter, benchmark_root, dataset_dir, session_ids)

    backend = SyncStorageBackend()
    validate_import(
        reporter,
        backend,
        dataset_dir,
        expected_session_count=len(session_ids),
        skip_import=args.skip_import,
        warm_cache=not args.no_warm_cache,
    )

    if session_ids:
        validate_storage_readback(reporter, dataset_dir, session_ids)
        validate_cache_behavior(reporter, backend, session_ids[0], args.require_redis)
        validate_write_delete_cycle(reporter, backend)
        if args.skip_workflow:
            reporter.section("测试 7: Agent 工作流回归")
            reporter.skip("Agent 工作流回归", "已指定 --skip-workflow")
        else:
            validate_workflow_regression(reporter, backend, dataset_dir, session_ids[0])
    else:
        reporter.skip("file_store 读回回归", "未发现可用 session")
        reporter.skip("Redis cache 回归", "未发现可用 session")
        reporter.skip("写入/删除回归", "未发现可用 session")
        reporter.skip("Agent 工作流回归", "未发现可用 session")

    failed = reporter.summary()
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())