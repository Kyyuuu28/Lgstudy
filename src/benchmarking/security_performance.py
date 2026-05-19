from __future__ import annotations

import json
import os
import socket
import statistics
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

import psutil
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.memory import InMemorySaver

from src.core import SafeMemorySaver, SecurityLogger
from src.core.access_control import AccessController, Permission, RolePolicy
from src.tamper_proof import HashableData, TamperLogger, TamperProofEngine
from src.tamper_proof.serializer import HashComputer


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BENCHMARK_ROOT = PROJECT_ROOT / "data" / "benchmark_suite_real"


@dataclass
class LatencySummary:
    count: int
    min_ms: float
    avg_ms: float
    stddev_ms: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float


class ResourceMonitor:
    def __init__(self, sample_interval_s: float = 0.02) -> None:
        self._sample_interval_s = sample_interval_s
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._samples: list[dict[str, float]] = []
        self._process = psutil.Process(os.getpid())
        self._started_at_utc = ""
        self._ended_at_utc = ""
        self._process_cpu_start_seconds = 0.0
        self._process_cpu_end_seconds = 0.0
        self._process_io_start: Optional[Any] = None
        self._process_io_end: Optional[Any] = None
        self._system_disk_io_start: Optional[Any] = None
        self._system_disk_io_end: Optional[Any] = None

    def start(self) -> None:
        self._started_at_utc = utc_now()
        self._process.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None)
        self._process_cpu_start_seconds = sum(self._process.cpu_times()[:2])
        self._process_io_start = self._safe_process_io_counters()
        self._system_disk_io_start = self._safe_system_disk_io_counters()
        self._thread = threading.Thread(target=self._run, name="resource-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> dict[str, Any]:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self._process_cpu_end_seconds = sum(self._process.cpu_times()[:2])
        self._process_io_end = self._safe_process_io_counters()
        self._system_disk_io_end = self._safe_system_disk_io_counters()
        self._ended_at_utc = utc_now()
        return self._build_summary()

    def _run(self) -> None:
        while not self._stop_event.is_set():
            sample = {
                "timestamp": time.time(),
                "system_cpu_percent": psutil.cpu_percent(interval=None),
                "system_memory_percent": psutil.virtual_memory().percent,
                "process_cpu_percent": self._process.cpu_percent(interval=None),
                "process_rss_bytes": float(self._process.memory_info().rss),
            }
            with self._lock:
                self._samples.append(sample)
            time.sleep(self._sample_interval_s)

    def _safe_process_io_counters(self) -> Optional[Any]:
        try:
            return self._process.io_counters()
        except Exception:
            return None

    def _safe_system_disk_io_counters(self) -> Optional[Any]:
        try:
            return psutil.disk_io_counters()
        except Exception:
            return None

    def _delta(self, start: Optional[Any], end: Optional[Any], field: str) -> int:
        if start is None or end is None:
            return 0
        return int(getattr(end, field, 0) - getattr(start, field, 0))

    def _build_summary(self) -> dict[str, Any]:
        with self._lock:
            samples = list(self._samples)

        system_cpu = [sample["system_cpu_percent"] for sample in samples]
        system_memory = [sample["system_memory_percent"] for sample in samples]
        process_cpu = [sample["process_cpu_percent"] for sample in samples]
        process_rss = [sample["process_rss_bytes"] for sample in samples]

        return {
            "sampling": {
                "interval_seconds": self._sample_interval_s,
                "sample_count": len(samples),
                "started_at_utc": self._started_at_utc,
                "ended_at_utc": self._ended_at_utc,
            },
            "system_cpu_percent": {
                "avg": statistics.fmean(system_cpu) if system_cpu else 0.0,
                "peak": max(system_cpu) if system_cpu else 0.0,
            },
            "system_memory_percent": {
                "avg": statistics.fmean(system_memory) if system_memory else 0.0,
                "peak": max(system_memory) if system_memory else 0.0,
            },
            "process_cpu_percent": {
                "avg": statistics.fmean(process_cpu) if process_cpu else 0.0,
                "peak": max(process_cpu) if process_cpu else 0.0,
                "cpu_time_seconds": max(self._process_cpu_end_seconds - self._process_cpu_start_seconds, 0.0),
            },
            "process_memory": {
                "rss_avg_bytes": statistics.fmean(process_rss) if process_rss else 0.0,
                "rss_peak_bytes": max(process_rss) if process_rss else 0.0,
            },
            "process_io_bytes": {
                "read_delta": self._delta(self._process_io_start, self._process_io_end, "read_bytes"),
                "write_delta": self._delta(self._process_io_start, self._process_io_end, "write_bytes"),
            },
            "system_disk_io_bytes": {
                "read_delta": self._delta(self._system_disk_io_start, self._system_disk_io_end, "read_bytes"),
                "write_delta": self._delta(self._system_disk_io_start, self._system_disk_io_end, "write_bytes"),
            },
        }


def format_bytes(num_bytes: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(num_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            return f"{value:.2f}{unit}"
        value /= 1024.0
    return f"{value:.2f}TB"


def quiet_security_logger() -> SecurityLogger:
    return SecurityLogger(
        tamper_logger=TamperLogger(enable_console=False),
        enable_console=False,
    )


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def json_bytes(value: Any) -> int:
    return len(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    )


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    ordered = sorted(values)
    position = ratio * (len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def summarize_latencies(values: list[float]) -> LatencySummary:
    if not values:
        return LatencySummary(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    return LatencySummary(
        count=len(values),
        min_ms=min(values),
        avg_ms=statistics.fmean(values),
        stddev_ms=statistics.stdev(values) if len(values) > 1 else 0.0,
        p50_ms=percentile(values, 0.50),
        p95_ms=percentile(values, 0.95),
        p99_ms=percentile(values, 0.99),
        max_ms=max(values),
    )


def resolve_dataset_dir(benchmark_root: Path) -> Path:
    root_manifest = read_json(benchmark_root / "manifest.json")
    manifest_dataset = root_manifest.get("petclinic", {}).get("dataset_dir")
    if manifest_dataset:
        return Path(manifest_dataset).resolve()

    candidates = sorted((benchmark_root / "petclinic_runs").glob("*/dataset"))
    if candidates:
        return candidates[-1].resolve()

    raise FileNotFoundError(f"未找到 benchmark dataset 目录: {benchmark_root}")


def load_multi_agent_payloads(benchmark_root: Path, sample_limit: Optional[int]) -> list[dict[str, Any]]:
    manifest = read_json(benchmark_root / "multi_agent_tasks" / "manifest.json")
    payloads: list[dict[str, Any]] = []
    for group in manifest.get("groups", []):
        group_id = group["group_id"]
        group_data = read_json(benchmark_root / "multi_agent_tasks" / f"{group_id}.json")
        for index, memory_entry in enumerate(group_data.get("memory_entries", []), start=1):
            payloads.append(
                {
                    "group_id": group_id,
                    "entry_index": index,
                    "memory_entry": memory_entry,
                    "final_report": group_data.get("final_report", {}),
                    "summary_snapshot": group_data.get("summary_snapshot", {}),
                }
            )
            if sample_limit is not None and len(payloads) >= sample_limit:
                return payloads
    return payloads


def load_tamper_scenarios(benchmark_root: Path) -> list[dict[str, Any]]:
    manifest = read_json(benchmark_root / "tamper_scenarios" / "manifest.json")
    scenarios: list[dict[str, Any]] = []
    for item in manifest.get("scenarios", []):
        scenario_path = benchmark_root / "tamper_scenarios" / f"{item['scenario_id']}.json"
        scenario = read_json(scenario_path)
        scenario["scenario_id"] = item["scenario_id"]
        scenarios.append(scenario)
    return scenarios


def build_config(thread_id: str, actor_id: str = "benchmark-runner") -> dict[str, Any]:
    return {
        "configurable": {
            "thread_id": thread_id,
            "checkpoint_ns": "",
            "actor_id": actor_id,
        }
    }


def build_checkpoint(payload: dict[str, Any], version: str) -> dict[str, Any]:
    checkpoint = empty_checkpoint()
    checkpoint["channel_values"] = {"payload": payload}
    checkpoint["channel_versions"] = {"payload": version}
    return checkpoint


def benchmark_checkpoint_path(saver: Any, payloads: Iterable[dict[str, Any]], thread_prefix: str) -> dict[str, Any]:
    write_latencies: list[float] = []
    read_latencies: list[float] = []
    cpu_write_start = time.process_time()
    result_configs: list[dict[str, Any]] = []

    for index, payload in enumerate(payloads, start=1):
        config = build_config(f"{thread_prefix}-{index}")
        checkpoint = build_checkpoint(payload, str(index))
        wall_start = time.perf_counter()
        result_config = saver.put(
            config,
            checkpoint,
            metadata={"source": "benchmark", "step": index},
            new_versions={"payload": str(index)},
        )
        write_latencies.append((time.perf_counter() - wall_start) * 1000)
        result_configs.append(result_config)

    cpu_write_ms = (time.process_time() - cpu_write_start) * 1000

    cpu_read_start = time.process_time()
    metadata_sizes: list[int] = []
    for result_config in result_configs:
        wall_start = time.perf_counter()
        loaded = saver.get_tuple(result_config)
        read_latencies.append((time.perf_counter() - wall_start) * 1000)
        if loaded is None:
            raise RuntimeError("benchmark 读取结果为空")
        metadata_sizes.append(json_bytes(loaded.metadata or {}))
    cpu_read_ms = (time.process_time() - cpu_read_start) * 1000

    return {
        "write_latency_ms": asdict(summarize_latencies(write_latencies)),
        "read_latency_ms": asdict(summarize_latencies(read_latencies)),
        "cpu_write_ms_total": cpu_write_ms,
        "cpu_read_ms_total": cpu_read_ms,
        "cpu_write_ms_per_op": cpu_write_ms / len(write_latencies) if write_latencies else 0.0,
        "cpu_read_ms_per_op": cpu_read_ms / len(read_latencies) if read_latencies else 0.0,
        "metadata_size_bytes_avg": statistics.fmean(metadata_sizes) if metadata_sizes else 0.0,
        "metadata_size_bytes_max": max(metadata_sizes) if metadata_sizes else 0,
    }


def benchmark_memory_latency(payloads: list[dict[str, Any]]) -> dict[str, Any]:
    baseline = benchmark_checkpoint_path(InMemorySaver(), payloads, "baseline")
    secure = benchmark_checkpoint_path(
        SafeMemorySaver(security_logger=quiet_security_logger(), secret_key="benchmark-hmac-key"),
        payloads,
        "secure",
    )
    return {
        "baseline": baseline,
        "secure": secure,
        "cpu_overhead_ms_per_op": {
            "write": secure["cpu_write_ms_per_op"] - baseline["cpu_write_ms_per_op"],
            "read": secure["cpu_read_ms_per_op"] - baseline["cpu_read_ms_per_op"],
        },
        "storage_overhead_bytes_per_checkpoint": secure["metadata_size_bytes_avg"] - baseline["metadata_size_bytes_avg"],
    }


def benchmark_tamper_detection(scenarios: list[dict[str, Any]]) -> dict[str, Any]:
    engine = TamperProofEngine(strict_mode=False, logger=TamperLogger(enable_console=False))
    original_latencies: list[float] = []
    tampered_latencies: list[float] = []
    true_positive = 0
    true_negative = 0
    false_positive = 0
    false_negative = 0

    for scenario in scenarios:
        scenario_id = scenario["scenario_id"]
        original = HashableData.from_dict(scenario["original_hashable"])
        tampered = HashableData.from_dict(scenario["tampered_hashable"])
        original_result = engine.verify(original, key=f"{scenario_id}:original")
        tampered_result = engine.verify(tampered, key=f"{scenario_id}:tampered")
        original_latencies.append(original_result.verification_time_ms)
        tampered_latencies.append(tampered_result.verification_time_ms)

        if original_result.is_valid:
            true_negative += 1
        else:
            false_positive += 1

        if not tampered_result.is_valid:
            true_positive += 1
        else:
            false_negative += 1

    total = true_positive + true_negative + false_positive + false_negative
    return {
        "original_verification_ms": asdict(summarize_latencies(original_latencies)),
        "tampered_detection_ms": asdict(summarize_latencies(tampered_latencies)),
        "confusion_matrix": {
            "true_positive": true_positive,
            "true_negative": true_negative,
            "false_positive": false_positive,
            "false_negative": false_negative,
        },
        "accuracy": ((true_positive + true_negative) / total) if total else 0.0,
    }


def _benchmark_hmac_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    """T21 类型：内容篡改 + SHA-256 重算，由 HMAC 检测。

    攻击者同时修改内容并重新计算 SHA-256，绕过普通哈希校验。
    HMAC 因攻击者无 secret_key 无法伪造，故由 HMAC 捡出篡改。
    """
    scenario_id = scenario["scenario_id"]
    hmac_ctx = scenario.get("hmac_context", {})
    secret_key = hmac_ctx.get("secret_key_ref", "benchmark-hmac-key")
    stored_hmac: str = hmac_ctx.get("stored_hmac", "")

    hmac_hasher = HashComputer(secret_key=secret_key)

    original = HashableData.from_dict(scenario["original_hashable"])
    tampered = HashableData.from_dict(scenario["tampered_hashable"])

    # 原始数据：HMAC 应匹配
    t_orig_start = time.perf_counter()
    original_hmac_ok = hmac_hasher.verify_hmac(original.data, stored_hmac)
    original_detection_time_ms = (time.perf_counter() - t_orig_start) * 1000

    # 篡改数据：SHA-256 已被攻击者重算通过；HMAC 与原始不符
    t_tamp_start = time.perf_counter()
    tampered_hmac_ok = hmac_hasher.verify_hmac(tampered.data, stored_hmac)
    tampered_detection_time_ms = (time.perf_counter() - t_tamp_start) * 1000

    return {
        "scenario_id": scenario_id,
        "tamper_name": scenario.get("tamper_name", scenario_id),
        "target_kind": scenario.get("target_kind", "unknown"),
        "original_verification_time_ms": original_detection_time_ms,
        "tampered_detection_time_ms": tampered_detection_time_ms,
        "original_valid": original_hmac_ok,
        "tamper_detected": not tampered_hmac_ok,
        "expected_hash": stored_hmac,
        "computed_hash": "HMAC_MISMATCH" if not tampered_hmac_ok else stored_hmac,
    }


def _benchmark_chain_hash_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    """T22 类型：历史 checkpoint 回滚到当前位置，由链式哈希检测。

    攻击者用合法的旧 checkpoint 替换当前位置；SHA-256 本身有效，
    但 compute_chain_hash(旧数据, prev_chain) 与存储的 expected_chain_hash 不符。
    """
    scenario_id = scenario["scenario_id"]
    chain_ctx = scenario.get("chain_context", {})
    prev_chain_hash: str = chain_ctx.get("prev_chain_hash", "")
    expected_chain_hash: str = chain_ctx.get("expected_chain_hash", "")

    hasher = HashComputer()

    original = HashableData.from_dict(scenario["original_hashable"])
    tampered = HashableData.from_dict(scenario["tampered_hashable"])

    # 合法数据：compute_chain_hash(current_data, prev) 应等于 expected_chain_hash
    t_orig_start = time.perf_counter()
    original_chain = hasher.compute_chain_hash(original.data, prev_chain_hash)
    original_chain_ok = original_chain == expected_chain_hash
    original_detection_time_ms = (time.perf_counter() - t_orig_start) * 1000

    # 篡改数据（历史回放）：compute_chain_hash(historical_data, prev) != expected_chain_hash
    t_tamp_start = time.perf_counter()
    tampered_chain = hasher.compute_chain_hash(tampered.data, prev_chain_hash)
    tampered_chain_ok = tampered_chain == expected_chain_hash
    tampered_detection_time_ms = (time.perf_counter() - t_tamp_start) * 1000

    return {
        "scenario_id": scenario_id,
        "tamper_name": scenario.get("tamper_name", scenario_id),
        "target_kind": scenario.get("target_kind", "unknown"),
        "original_verification_time_ms": original_detection_time_ms,
        "tampered_detection_time_ms": tampered_detection_time_ms,
        "original_valid": original_chain_ok,
        "tamper_detected": not tampered_chain_ok,
        "expected_hash": expected_chain_hash,
        "computed_hash": tampered_chain,
    }


def _benchmark_rbac_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    """T23 类型：非法 actor_id 写入，由 RBAC 访问控制检测。

    合法 actor 持有匹配目标 thread 的角色可写入；非法 actor 角色的
    allowed_thread_patterns 不覆盖目标 thread，写操作被拒绝。
    """
    scenario_id = scenario["scenario_id"]
    rbac_ctx = scenario.get("rbac_context", {})

    protected_thread = rbac_ctx.get("protected_thread_id", "rbac-protected-thread-005")
    legit_actor = rbac_ctx.get("legitimate_actor_id", "diagnoser-agent")
    legit_role = rbac_ctx.get("legitimate_role", "diagnoser")
    legit_patterns = rbac_ctx.get("legitimate_allowed_patterns", ["rbac-protected-*"])
    illegal_actor = rbac_ctx.get("illegal_actor_id", "forged-actor")
    illegal_role = rbac_ctx.get("illegal_actor_role", "readonly")
    illegal_patterns = rbac_ctx.get("illegal_allowed_patterns", ["session-readonly-*"])

    controller = AccessController(enable=True)
    controller.register_role(RolePolicy(
        role=legit_role,
        allowed_thread_patterns=legit_patterns,
        permissions={Permission.READ, Permission.WRITE},
        description="合法诊断 Agent 角色",
    ))
    controller.register_role(RolePolicy(
        role=illegal_role,
        allowed_thread_patterns=illegal_patterns,
        permissions={Permission.READ},
        description="只读角色（无写权限）",
    ))
    controller.assign_role(legit_actor, legit_role)
    controller.assign_role(illegal_actor, illegal_role)

    # 合法 actor 写入
    t_orig_start = time.perf_counter()
    legit_decision = controller.check_access(legit_actor, protected_thread, Permission.WRITE)
    original_detection_time_ms = (time.perf_counter() - t_orig_start) * 1000

    # 非法 actor 写入
    t_tamp_start = time.perf_counter()
    illegal_decision = controller.check_access(illegal_actor, protected_thread, Permission.WRITE)
    tampered_detection_time_ms = (time.perf_counter() - t_tamp_start) * 1000

    return {
        "scenario_id": scenario_id,
        "tamper_name": scenario.get("tamper_name", scenario_id),
        "target_kind": scenario.get("target_kind", "unknown"),
        "original_verification_time_ms": original_detection_time_ms,
        "tampered_detection_time_ms": tampered_detection_time_ms,
        "original_valid": legit_decision.allowed,
        "tamper_detected": not illegal_decision.allowed,
        "expected_hash": scenario["original_hashable"].get("data_hash", ""),
        "computed_hash": scenario["tampered_hashable"].get("data_hash", ""),
    }


def benchmark_single_tamper_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    """运行单个篡改检测场景，按 primary_detector 分发至对应检测函数。"""
    primary_detector = scenario.get("detection_expectation", {}).get("primary_detector", "hash_check")

    if primary_detector == "hmac":
        return _benchmark_hmac_scenario(scenario)
    if primary_detector == "chain_hash":
        return _benchmark_chain_hash_scenario(scenario)
    if primary_detector == "rbac":
        return _benchmark_rbac_scenario(scenario)

    # 默认：SHA-256 哈希校验（原有逻辑）
    engine = TamperProofEngine(strict_mode=False, logger=TamperLogger(enable_console=False))
    scenario_id = scenario["scenario_id"]
    original = HashableData.from_dict(scenario["original_hashable"])
    tampered = HashableData.from_dict(scenario["tampered_hashable"])

    original_result = engine.verify(original, key=f"{scenario_id}:original")
    tampered_result = engine.verify(tampered, key=f"{scenario_id}:tampered")

    return {
        "scenario_id": scenario_id,
        "tamper_name": scenario.get("tamper_name", scenario_id),
        "target_kind": scenario.get("target_kind", "unknown"),
        "original_verification_time_ms": original_result.verification_time_ms,
        "tampered_detection_time_ms": tampered_result.verification_time_ms,
        "original_valid": original_result.is_valid,
        "tamper_detected": not tampered_result.is_valid,
        "expected_hash": tampered_result.expected_hash,
        "computed_hash": tampered_result.computed_hash,
    }


def benchmark_hash_overhead(payloads: list[dict[str, Any]]) -> dict[str, Any]:
    engine = TamperProofEngine(strict_mode=False, logger=TamperLogger(enable_console=False))
    raw_bytes = sum(json_bytes(payload) for payload in payloads)
    repeat_factor = max(1, int((8_000_000 + max(raw_bytes, 1) - 1) / max(raw_bytes, 1)))

    serialization_start = time.perf_counter()
    for _ in range(repeat_factor):
        for payload in payloads:
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    serialization_cpu_ms = (time.perf_counter() - serialization_start) * 1000

    wrap_start = time.perf_counter()
    wrapped_items: list[HashableData] = []
    for loop_index in range(repeat_factor):
        wrapped_items.extend(engine.wrap(payload, key=f"payload-{loop_index}-{index}") for index, payload in enumerate(payloads, start=1))
    wrap_cpu_ms = (time.perf_counter() - wrap_start) * 1000

    verify_latencies: list[float] = []
    verify_start = time.perf_counter()
    for index, item in enumerate(wrapped_items, start=1):
        result = engine.verify(item, key=f"payload-{index}")
        verify_latencies.append(result.verification_time_ms)
    verify_cpu_ms = (time.perf_counter() - verify_start) * 1000

    wrapped_bytes = sum(json_bytes(item.to_dict()) for item in wrapped_items)
    count = len(wrapped_items) or 1
    return {
        "baseline_serialization_cpu_ms_total": serialization_cpu_ms,
        "wrap_cpu_ms_total": wrap_cpu_ms,
        "verify_cpu_ms_total": verify_cpu_ms,
        "hash_operation_ms_total": wrap_cpu_ms + verify_cpu_ms,
        "repeat_factor": repeat_factor,
        "extra_wrap_cpu_ms_per_item": (wrap_cpu_ms - serialization_cpu_ms) / count,
        "extra_verify_cpu_ms_per_item": (verify_cpu_ms - serialization_cpu_ms) / count,
        "verify_latency_ms": asdict(summarize_latencies(verify_latencies)),
        "raw_payload_bytes_total": raw_bytes,
        "wrapped_payload_bytes_total": wrapped_bytes,
        "storage_overhead_bytes_total": wrapped_bytes - raw_bytes,
        "storage_overhead_bytes_per_item": (wrapped_bytes - raw_bytes) / count,
        "storage_overhead_ratio": (wrapped_bytes / raw_bytes) if raw_bytes else 0.0,
    }


def benchmark_concurrency(payloads: list[dict[str, Any]], agent_count: int, ops_per_agent: int) -> dict[str, Any]:
    saver = SafeMemorySaver(security_logger=quiet_security_logger(), secret_key="benchmark-hmac-key")
    shared_thread_id = "concurrency-benchmark"
    shared_config = build_config(shared_thread_id)
    results: list[tuple[dict[str, Any], dict[str, Any]]] = []
    failures: list[str] = []
    result_lock = threading.Lock()
    start_barrier = threading.Barrier(agent_count)

    def worker(agent_index: int) -> None:
        actor_id = f"agent-{agent_index + 1:02d}"
        try:
            start_barrier.wait(timeout=5)
        except threading.BrokenBarrierError:
            with result_lock:
                failures.append(f"{actor_id}: barrier broken")
            return

        for op_index in range(ops_per_agent):
            sequence = agent_index * ops_per_agent + op_index + 1
            payload = dict(payloads[sequence % len(payloads)])
            payload["concurrency_marker"] = {
                "actor_id": actor_id,
                "op_index": op_index,
                "sequence": sequence,
            }
            config = build_config(shared_thread_id, actor_id=actor_id)
            checkpoint = build_checkpoint(payload, str(sequence))
            try:
                result_config = saver.put(
                    config,
                    checkpoint,
                    metadata={"source": "concurrency", "step": sequence},
                    new_versions={"payload": str(sequence)},
                )
                loaded = saver.get_tuple(result_config)
                if loaded is None:
                    raise RuntimeError("checkpoint 读取为空")
                loaded_marker = loaded.checkpoint["channel_values"]["payload"]["concurrency_marker"]
                if loaded_marker != payload["concurrency_marker"]:
                    raise RuntimeError(f"数据冲突: expected={payload['concurrency_marker']} actual={loaded_marker}")
                with result_lock:
                    results.append((result_config, payload))
            except Exception as exc:
                with result_lock:
                    failures.append(f"{actor_id} op={op_index}: {exc}")

    workers = [threading.Thread(target=worker, args=(index,)) for index in range(agent_count)]
    wall_start = time.perf_counter()
    for worker_thread in workers:
        worker_thread.start()
    for worker_thread in workers:
        worker_thread.join(timeout=20)
    elapsed_ms = (time.perf_counter() - wall_start) * 1000

    alive_threads = [thread.name for thread in workers if thread.is_alive()]
    if alive_threads:
        failures.extend(f"未正常结束线程: {name}" for name in alive_threads)

    stored_items = list(saver.list(shared_config))
    expected_total = agent_count * ops_per_agent
    stored_total = len(stored_items)
    unique_sequences = {
        item.checkpoint["channel_values"]["payload"]["concurrency_marker"]["sequence"]
        for item in stored_items
    }
    conflict_count = len(failures)
    if stored_total != expected_total:
        conflict_count += abs(expected_total - stored_total)
    if len(unique_sequences) != expected_total:
        conflict_count += abs(expected_total - len(unique_sequences))

    return {
        "agent_count": agent_count,
        "ops_per_agent": ops_per_agent,
        "expected_total_operations": expected_total,
        "stored_total_operations": stored_total,
        "unique_sequence_count": len(unique_sequences),
        "elapsed_ms_total": elapsed_ms,
        "avg_ms_per_operation": elapsed_ms / expected_total if expected_total else 0.0,
        "conflict_count": conflict_count,
        "failures": failures[:20],
    }


def assess_report(report: dict[str, Any], memory_latency_threshold_ms: float, tamper_threshold_ms: float) -> dict[str, Any]:
    memory_secure = report["memory_latency"]["secure"]
    tamper = report["tamper_detection"]
    concurrency = report["concurrency"]
    return {
        "write_latency_within_threshold": memory_secure["write_latency_ms"]["p95_ms"] <= memory_latency_threshold_ms,
        "read_latency_within_threshold": memory_secure["read_latency_ms"]["p95_ms"] <= memory_latency_threshold_ms,
        "tamper_detection_within_threshold": tamper["tampered_detection_ms"]["p95_ms"] <= tamper_threshold_ms,
        "tamper_accuracy_is_100_percent": abs(tamper["accuracy"] - 1.0) < 1e-12,
        "concurrency_no_conflict": concurrency["conflict_count"] == 0,
    }


def finalize_assessment(report: dict[str, Any], memory_latency_threshold_ms: float, tamper_threshold_ms: float) -> dict[str, Any]:
    assessment = assess_report(report, memory_latency_threshold_ms, tamper_threshold_ms)
    assessment["all_hard_requirements_passed"] = all(assessment.values())
    assessment["overhead_acceptable"] = assessment["all_hard_requirements_passed"]
    return assessment


def generate_security_performance_report(
    benchmark_root: Path | str = DEFAULT_BENCHMARK_ROOT,
    sample_limit: int = 200,
    agent_count: int = 10,
    ops_per_agent: int = 20,
    memory_latency_threshold_ms: float = 500.0,
    tamper_threshold_ms: float = 100.0,
) -> dict[str, Any]:
    benchmark_root = Path(benchmark_root).resolve()
    dataset_dir = resolve_dataset_dir(benchmark_root)
    payloads = load_multi_agent_payloads(benchmark_root, sample_limit)
    scenarios = load_tamper_scenarios(benchmark_root)
    if not payloads:
        raise RuntimeError("未加载到可用于性能测试的 memory payload")
    if not scenarios:
        raise RuntimeError("未加载到篡改场景")

    resource_monitor = ResourceMonitor()
    resource_monitor.start()
    started_at = utc_now()
    report: dict[str, Any] = {
        "started_at_utc": started_at,
        "benchmark_root": str(benchmark_root),
        "dataset_dir": str(dataset_dir),
        "sample_limit": sample_limit,
        "payload_count": len(payloads),
        "tamper_scenario_count": len(scenarios),
        "thresholds_ms": {
            "memory_latency": memory_latency_threshold_ms,
            "tamper_detection": tamper_threshold_ms,
        },
        "runtime_context": {
            "host": socket.gethostname(),
            "pid": os.getpid(),
            "started_at_utc": started_at,
        },
    }

    report["memory_latency"] = benchmark_memory_latency(payloads)
    report["tamper_detection"] = benchmark_tamper_detection(scenarios)
    report["concurrency"] = benchmark_concurrency(payloads, agent_count, ops_per_agent)
    report["hash_overhead"] = benchmark_hash_overhead(payloads)
    report["native_resource_usage"] = resource_monitor.stop()

    ended_at = utc_now()
    report["ended_at_utc"] = ended_at
    report["runtime_context"]["ended_at_utc"] = ended_at
    report["assessment"] = finalize_assessment(report, memory_latency_threshold_ms, tamper_threshold_ms)
    return report


def write_report(report: dict[str, Any], output_path: Path | str) -> Path:
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def build_default_output_path(benchmark_root: Path | str) -> Path:
    benchmark_root = Path(benchmark_root).resolve()
    return benchmark_root / "performance_reports" / f"security_performance_{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"


def print_summary(report: dict[str, Any], output_path: Path) -> None:
    assessment = report["assessment"]
    memory = report["memory_latency"]["secure"]
    tamper = report["tamper_detection"]
    concurrency = report["concurrency"]
    hash_overhead = report["hash_overhead"]
    native_resources = report["native_resource_usage"]

    print("=" * 72)
    print("Security Performance Benchmark")
    print("=" * 72)
    print(f"benchmark_root: {report['benchmark_root']}")
    print(f"dataset_dir: {report['dataset_dir']}")
    print(f"host: {report['runtime_context']['host']} pid: {report['runtime_context']['pid']}")
    print(f"started_at_utc: {report['started_at_utc']}")
    print(f"ended_at_utc: {report['ended_at_utc']}")
    print()
    print("[记忆读写延迟]")
    print(f"  write p95={memory['write_latency_ms']['p95_ms']:.3f}ms max={memory['write_latency_ms']['max_ms']:.3f}ms")
    print(f"  read  p95={memory['read_latency_ms']['p95_ms']:.3f}ms max={memory['read_latency_ms']['max_ms']:.3f}ms")
    print("[篡改检测]")
    print(f"  detect p95={tamper['tampered_detection_ms']['p95_ms']:.3f}ms max={tamper['tampered_detection_ms']['max_ms']:.3f}ms accuracy={tamper['accuracy']:.4f}")
    print("[10 Agent 并发]")
    print(f"  expected={concurrency['expected_total_operations']} stored={concurrency['stored_total_operations']} conflicts={concurrency['conflict_count']}")
    print("[哈希额外开销]")
    print(f"  extra wrap cpu/item={hash_overhead['extra_wrap_cpu_ms_per_item']:.4f}ms extra verify cpu/item={hash_overhead['extra_verify_cpu_ms_per_item']:.4f}ms")
    print(f"  storage overhead/item={hash_overhead['storage_overhead_bytes_per_item']:.1f}B ratio={hash_overhead['storage_overhead_ratio']:.3f}x")
    print("[Python 原生资源采样]")
    print(f"  system cpu avg={native_resources['system_cpu_percent']['avg']:.2f}% peak={native_resources['system_cpu_percent']['peak']:.2f}%")
    print(f"  system mem avg={native_resources['system_memory_percent']['avg']:.2f}% peak={native_resources['system_memory_percent']['peak']:.2f}%")
    print(f"  process rss avg={format_bytes(native_resources['process_memory']['rss_avg_bytes'])} peak={format_bytes(native_resources['process_memory']['rss_peak_bytes'])}")
    print(f"  process io read={format_bytes(native_resources['process_io_bytes']['read_delta'])} write={format_bytes(native_resources['process_io_bytes']['write_delta'])}")
    print("[结论]")
    print(f"  all_hard_requirements_passed={assessment['all_hard_requirements_passed']}")
    print(f"  overhead_acceptable={assessment['overhead_acceptable']}")
    print(f"  report={output_path}")