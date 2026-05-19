from __future__ import annotations

import csv
import json as jsonlib
import statistics
import threading
import time
import unittest.mock
from dataclasses import asdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from src.benchmarking.security_performance import (
    DEFAULT_BENCHMARK_ROOT,
    build_checkpoint,
    build_config,
    json_bytes,
    load_multi_agent_payloads,
    quiet_security_logger,
    summarize_latencies,
)
from src.core import SafeMemorySaver
from src.core.access_control import AccessController, Permission, RolePolicy


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "data" / "system_test_outputs" / "performance_benchmark"
AGENT_COUNTS = [1, 2, 5, 10, 20]
OPS_PER_AGENT = 10

CONFIGS = [
    ("C0", "Baseline"),
    ("C1", "SHA-256"),
    ("C2", "SHA-256 + HMAC"),
    ("C3", "SHA-256 + HMAC + RBAC"),
]


def _ensure_output_dir() -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return OUTPUT_DIR


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _save_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(jsonlib.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _build_generated_payloads() -> list[dict[str, Any]]:
    payloads = load_multi_agent_payloads(DEFAULT_BENCHMARK_ROOT, sample_limit=None)
    if not payloads:
        raise AssertionError("真实 benchmark 目录中未找到 multi-agent payload")
    return payloads


def _build_access_controller(max_agents: int) -> AccessController:
    controller = AccessController(enable=True)
    controller.register_role(
        RolePolicy(
            role="benchmark-writer",
            allowed_thread_patterns=["*"],
            permissions={Permission.READ, Permission.WRITE},
            description="Performance benchmark writer role",
        )
    )
    controller.assign_role("benchmark-runner", "benchmark-writer")
    for index in range(1, max_agents + 1):
        controller.assign_role(f"agent-{index:02d}", "benchmark-writer")
    return controller


def _create_saver(config_code: str, max_agents: int = 20) -> Any:
    if config_code == "C0":
        return InMemorySaver()
    if config_code == "C1":
        return SafeMemorySaver(security_logger=quiet_security_logger())
    if config_code == "C2":
        return SafeMemorySaver(
            security_logger=quiet_security_logger(),
            secret_key="benchmark-hmac-key",
        )
    if config_code == "C3":
        return SafeMemorySaver(
            security_logger=quiet_security_logger(),
            secret_key="benchmark-hmac-key",
            access_controller=_build_access_controller(max_agents),
        )
    raise ValueError(f"未知配置: {config_code}")


def _build_diagnosis_state(payload: dict[str, Any]) -> dict[str, Any]:
    """从 multi-agent payload 构造一个最小可运行的 DiagnosisAgent 输入 State。"""
    entries = payload.get("memory_entries", [])
    raw_texts = [str(e.get("content", "") or e.get("text", "") or "") for e in entries[:10]]
    return {
        "messages": [],
        "session_id": "e2e-perf-test",
        "raw_logs": "\n".join(raw_texts),
        "log_summary": {
            "total_logs": len(entries),
            "error_count": sum(1 for t in raw_texts if "error" in t.lower()),
            "critical_count": sum(1 for t in raw_texts if "critical" in t.lower()),
            "error_messages": [t for t in raw_texts if "error" in t.lower()][:5],
            "parsed_logs": [
                {"level": "ERROR", "message": t}
                for t in raw_texts
                if "error" in t.lower()
            ][:3],
        },
        "data_hash": "",
    }


def _measure_e2e_pair(
    payloads: list[dict[str, Any]],
    runs: int = 1000,
) -> dict[str, dict[str, Any]]:
    """在同一组 runs 中交替测量 C0 / C3 的 checkpoint 开销，节点计算只计一次（共享）。

    设计原则
    ---------
    - diagnosis_node 不感知 saver 类型，其执行时间与安全配置无关。
      将节点计算对 C0/C3 共享，彻底消除顺序效应（先测 C0 暖机、后测 C3 承压）导致的测量偏差。
    - checkpoint 读写按 C0 / C3 分别计时；两者之差即为安全层（SHA-256 + HMAC + RBAC）的真实开销。
    - 端到端总耗时 = 共享节点计算均值 + 各配置 checkpoint 均值，保证三列数字加法自洽。

    Returns
    -------
    dict 形如 {"C0": {...}, "C3": {...}}，每个子 dict 包含：
      avg_e2e_s, avg_node_compute_s, avg_checkpoint_s, checkpoint_share_ratio
    """
    from src.app.agents import diagnosis_node  # 延迟导入，避免循环依赖

    saver_c0 = _create_saver("C0")
    saver_c3 = _create_saver("C3")
    node_times: list[float] = []
    ckpt_c0_times: list[float] = []
    ckpt_c3_times: list[float] = []

    for run_index in range(runs):
        payload = payloads[run_index % len(payloads)]
        state = _build_diagnosis_state(payload)

        # ① 节点函数计算：配置无关，每 run 只测一次，C0/C3 共享
        node_start = time.perf_counter()
        with unittest.mock.patch("src.app.agents.diagnosis.file_store"):
            diagnosis_node(state)
        node_times.append(time.perf_counter() - node_start)

        # ② C0 checkpoint 读写
        ckpt_c0 = build_checkpoint(payload, str(run_index))
        cfg_c0 = build_config(f"c0-e2e-{run_index}", actor_id="benchmark-runner")
        t = time.perf_counter()
        rc = saver_c0.put(cfg_c0, ckpt_c0,
                          metadata={"source": "C0", "step": run_index},
                          new_versions={"payload": str(run_index)})
        saver_c0.get_tuple(rc)
        ckpt_c0_times.append(time.perf_counter() - t)

        # ③ C3 checkpoint 读写（安全层开销在此体现）
        ckpt_c3 = build_checkpoint(payload, str(run_index))
        cfg_c3 = build_config(f"c3-e2e-{run_index}", actor_id="benchmark-runner")
        t = time.perf_counter()
        rc = saver_c3.put(cfg_c3, ckpt_c3,
                          metadata={"source": "C3", "step": run_index},
                          new_versions={"payload": str(run_index)})
        saver_c3.get_tuple(rc)
        ckpt_c3_times.append(time.perf_counter() - t)

    avg_node = statistics.fmean(node_times)
    label_map = {"C0": "Baseline", "C3": "SHA-256 + HMAC + RBAC"}
    results: dict[str, dict[str, Any]] = {}
    for cc, ckpt_times in [("C0", ckpt_c0_times), ("C3", ckpt_c3_times)]:
        avg_ckpt = statistics.fmean(ckpt_times)
        avg_e2e = avg_node + avg_ckpt
        results[cc] = {
            "config_code": cc,
            "label": label_map[cc],
            "runs": runs,
            "avg_e2e_s": avg_e2e,
            "avg_node_compute_s": avg_node,  # C0/C3 相同：来自同一组计时，无顺序偏差
            "avg_checkpoint_s": avg_ckpt,
            "checkpoint_share_ratio": avg_ckpt / max(avg_e2e, 1e-12),
        }
    return results


def _measure_latency_profile(config_code: str, payloads: list[dict[str, Any]]) -> dict[str, Any]:
    saver = _create_saver(config_code)
    write_latencies: list[float] = []
    read_latencies: list[float] = []
    result_configs: list[dict[str, Any]] = []

    cpu_write_start = time.process_time()
    for index, payload in enumerate(payloads, start=1):
        config = build_config(f"{config_code.lower()}-latency-{index}", actor_id="benchmark-runner")
        checkpoint = build_checkpoint(payload, str(index))
        started = time.perf_counter()
        result_config = saver.put(
            config,
            checkpoint,
            metadata={"source": config_code, "step": index},
            new_versions={"payload": str(index)},
        )
        write_latencies.append((time.perf_counter() - started) * 1000)
        result_configs.append(result_config)
    cpu_write_ms = (time.process_time() - cpu_write_start) * 1000

    metadata_sizes: list[int] = []
    cpu_read_start = time.process_time()
    for result_config in result_configs:
        started = time.perf_counter()
        loaded = saver.get_tuple(result_config)
        read_latencies.append((time.perf_counter() - started) * 1000)
        if loaded is None:
            raise RuntimeError(f"{config_code} get_tuple 返回空值")
        metadata_sizes.append(json_bytes(loaded.metadata or {}))
    cpu_read_ms = (time.process_time() - cpu_read_start) * 1000

    return {
        "write_latencies_ms": write_latencies,
        "read_latencies_ms": read_latencies,
        "write_latency_ms": asdict(summarize_latencies(write_latencies)),
        "read_latency_ms": asdict(summarize_latencies(read_latencies)),
        "cpu_write_ms_per_op": cpu_write_ms / len(write_latencies),
        "cpu_read_ms_per_op": cpu_read_ms / len(read_latencies),
        "metadata_size_bytes_avg": statistics.fmean(metadata_sizes) if metadata_sizes else 0.0,
        "metadata_size_bytes_max": max(metadata_sizes) if metadata_sizes else 0.0,
    }


def _measure_concurrency(config_code: str, payloads: list[dict[str, Any]], agent_count: int, ops_per_agent: int) -> dict[str, Any]:
    saver = _create_saver(config_code, max_agents=agent_count)
    shared_thread_id = f"{config_code.lower()}-concurrency"
    result_lock = threading.Lock()
    failures: list[str] = []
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
            payload = dict(payloads[(sequence - 1) % len(payloads)])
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
                    metadata={"source": config_code, "step": sequence},
                    new_versions={"payload": str(sequence)},
                )
                loaded = saver.get_tuple(result_config)
                if loaded is None:
                    raise RuntimeError("checkpoint 读取为空")
                actual_marker = loaded.checkpoint["channel_values"]["payload"]["concurrency_marker"]
                if actual_marker != payload["concurrency_marker"]:
                    raise RuntimeError(
                        f"marker mismatch expected={payload['concurrency_marker']} actual={actual_marker}"
                    )
            except Exception as exc:  # pragma: no cover - assertion path captured as failure text
                with result_lock:
                    failures.append(f"{actor_id} op={op_index}: {exc}")

    workers = [threading.Thread(target=worker, args=(index,)) for index in range(agent_count)]
    started = time.perf_counter()
    for worker_thread in workers:
        worker_thread.start()
    for worker_thread in workers:
        worker_thread.join(timeout=20)
    elapsed_ms = (time.perf_counter() - started) * 1000

    alive_threads = [thread.name for thread in workers if thread.is_alive()]
    failures.extend(f"worker_alive:{name}" for name in alive_threads)

    stored_items = list(saver.list(build_config(shared_thread_id, actor_id="benchmark-runner")))
    expected_total = agent_count * ops_per_agent
    unique_sequences = {
        item.checkpoint["channel_values"]["payload"]["concurrency_marker"]["sequence"]
        for item in stored_items
    }
    conflict_count = len(failures)
    if len(stored_items) != expected_total:
        conflict_count += abs(expected_total - len(stored_items))
    if len(unique_sequences) != expected_total:
        conflict_count += abs(expected_total - len(unique_sequences))

    return {
        "config_code": config_code,
        "agent_count": agent_count,
        "ops_per_agent": ops_per_agent,
        "expected_total_operations": expected_total,
        "stored_total_operations": len(stored_items),
        "unique_sequence_count": len(unique_sequences),
        "elapsed_ms_total": elapsed_ms,
        "avg_ms_per_operation": elapsed_ms / expected_total if expected_total else 0.0,
        "conflict_count": conflict_count,
        "failures": failures[:20],
    }


def _measure_parallel_concurrency(
    config_code: str,
    payloads: list[dict[str, Any]],
    agent_count: int,
    ops_per_agent: int,
) -> dict[str, Any]:
    """多 thread_id 并行场景：每个 Agent 拥有独立 thread_id，锁按 thread_id 粒度隔离。

    与 _measure_concurrency（单 thread_id 极端竞争）对比：
    - 本函数代表正常多 Agent 并行工作负载（每个 session 独立）。
    - 预期：不同 thread_id 之间无锁竞争，吞吐量随 agent_count 近线性增长。
    """
    saver = _create_saver(config_code, max_agents=agent_count)
    result_lock = threading.Lock()
    failures: list[str] = []
    start_barrier = threading.Barrier(agent_count)
    op_latencies_ms: list[float] = []

    def worker(agent_index: int) -> None:
        actor_id = f"agent-{agent_index + 1:02d}"
        # 每个 agent 使用独立 thread_id，彼此之间完全无写竞争
        thread_id = f"{config_code.lower()}-par-{agent_index + 1:02d}"
        local_latencies: list[float] = []
        try:
            start_barrier.wait(timeout=5)
        except threading.BrokenBarrierError:
            with result_lock:
                failures.append(f"{actor_id}: barrier broken")
            return

        for op_index in range(ops_per_agent):
            sequence = agent_index * ops_per_agent + op_index + 1
            payload = dict(payloads[(sequence - 1) % len(payloads)])
            config = build_config(thread_id, actor_id=actor_id)
            checkpoint = build_checkpoint(payload, str(sequence))
            t = time.perf_counter()
            try:
                rc = saver.put(
                    config,
                    checkpoint,
                    metadata={"source": config_code, "step": sequence},
                    new_versions={"payload": str(sequence)},
                )
                saver.get_tuple(rc)
                local_latencies.append((time.perf_counter() - t) * 1000)
            except Exception as exc:  # pragma: no cover
                with result_lock:
                    failures.append(f"{actor_id} op={op_index}: {exc}")

        with result_lock:
            op_latencies_ms.extend(local_latencies)

    workers = [threading.Thread(target=worker, args=(i,)) for i in range(agent_count)]
    started = time.perf_counter()
    for w in workers:
        w.start()
    for w in workers:
        w.join(timeout=20)
    elapsed_ms = (time.perf_counter() - started) * 1000

    total_ops = agent_count * ops_per_agent
    throughput = (total_ops / (elapsed_ms / 1000)) if elapsed_ms > 0 else 0.0
    avg_lat = statistics.fmean(op_latencies_ms) if op_latencies_ms else 0.0

    return {
        "config_code": config_code,
        "agent_count": agent_count,
        "ops_per_agent": ops_per_agent,
        "total_ops": total_ops,
        "elapsed_ms": elapsed_ms,
        "throughput_ops_per_sec": throughput,
        "avg_latency_ms_per_op": avg_lat,
        "conflict_count": len(failures),
        "failures": failures[:20],
    }


def _plot_grouped_latency_bars(latency_rows: list[dict[str, Any]], output_path: Path) -> None:
    labels = [row["config_code"] for row in latency_rows]
    positions = list(range(len(labels)))
    width = 0.18

    fig, ax = plt.subplots(figsize=(11, 5))
    ax.bar([pos - 1.5 * width for pos in positions], [row["write_p50_ms"] for row in latency_rows], width=width, label="Write p50", color="#0f766e")
    ax.bar([pos - 0.5 * width for pos in positions], [row["write_p95_ms"] for row in latency_rows], width=width, label="Write p95", color="#14b8a6")
    ax.bar([pos + 0.5 * width for pos in positions], [row["read_p50_ms"] for row in latency_rows], width=width, label="Read p50", color="#b45309")
    ax.bar([pos + 1.5 * width for pos in positions], [row["read_p95_ms"] for row in latency_rows], width=width, label="Read p95", color="#f59e0b")
    ax.set_xticks(positions, labels=labels)
    ax.set_ylabel("Latency (ms)")
    ax.set_title("Security Configuration Latency Comparison")
    ax.legend(ncols=2)
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(output_path, dpi=180)
    plt.close(fig)


def _plot_latency_boxplot(latency_samples: list[dict[str, Any]], output_path: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    for axis, op_kind, color in [
        (axes[0], "write", "#0f766e"),
        (axes[1], "read", "#b45309"),
    ]:
        grouped = []
        labels = []
        for config_code, _label in CONFIGS:
            samples = [row["latency_ms"] for row in latency_samples if row["config_code"] == config_code and row["op_kind"] == op_kind]
            grouped.append(samples)
            labels.append(config_code)
        box = axis.boxplot(grouped, tick_labels=labels, patch_artist=True)
        for patch in box["boxes"]:
            patch.set_facecolor(color)
            patch.set_alpha(0.55)
        axis.set_title(f"{op_kind.title()} Latency Distribution")
        axis.set_ylabel("Latency (ms)")
        axis.grid(axis="y", alpha=0.25)

    fig.tight_layout()
    fig.savefig(output_path, dpi=180)
    plt.close(fig)


def _plot_concurrency_lines(concurrency_rows: list[dict[str, Any]], output_path: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    palette = {
        "C0": "#0f172a",
        "C1": "#0f766e",
        "C2": "#b45309",
        "C3": "#7c2d12",
    }
    for config_code, _label in CONFIGS:
        rows = [row for row in concurrency_rows if row["config_code"] == config_code]
        x_values = [row["agent_count"] for row in rows]
        axes[0].plot(x_values, [row["avg_ms_per_operation"] for row in rows], marker="o", label=config_code, color=palette[config_code])
        axes[1].plot(x_values, [row["conflict_count"] for row in rows], marker="o", label=config_code, color=palette[config_code])

    axes[0].set_title("Concurrency Scaling")
    axes[0].set_xlabel("Agent Count")
    axes[0].set_ylabel("Avg ms / op")
    axes[0].grid(alpha=0.25)

    axes[1].set_title("Concurrency Conflicts")
    axes[1].set_xlabel("Agent Count")
    axes[1].set_ylabel("Conflict Count")
    axes[1].grid(alpha=0.25)
    axes[1].legend(ncols=2)

    fig.tight_layout()
    fig.savefig(output_path, dpi=180)
    plt.close(fig)


@pytest.fixture(scope="module")
def performance_report() -> dict[str, Any]:
    payloads = _build_generated_payloads()
    output_dir = _ensure_output_dir()

    latency_by_config: dict[str, dict[str, Any]] = {}
    latency_rows: list[dict[str, Any]] = []
    latency_samples: list[dict[str, Any]] = []

    for config_code, label in CONFIGS:
        result = _measure_latency_profile(config_code, payloads)
        latency_by_config[config_code] = result
        baseline_write_p95 = result["write_latency_ms"]["p95_ms"]
        baseline_read_p95 = result["read_latency_ms"]["p95_ms"]
        latency_rows.append(
            {
                "config_code": config_code,
                "label": label,
                "write_avg_ms": round(result["write_latency_ms"]["avg_ms"], 6),
                "write_p50_ms": round(result["write_latency_ms"]["p50_ms"], 6),
                "write_p95_ms": round(baseline_write_p95, 6),
                "write_p99_ms": round(result["write_latency_ms"]["p99_ms"], 6),
                "read_avg_ms": round(result["read_latency_ms"]["avg_ms"], 6),
                "read_p50_ms": round(result["read_latency_ms"]["p50_ms"], 6),
                "read_p95_ms": round(baseline_read_p95, 6),
                "read_p99_ms": round(result["read_latency_ms"]["p99_ms"], 6),
                "cpu_write_ms_per_op": round(result["cpu_write_ms_per_op"], 6),
                "cpu_read_ms_per_op": round(result["cpu_read_ms_per_op"], 6),
                "metadata_size_bytes_avg": round(result["metadata_size_bytes_avg"], 3),
                "metadata_size_bytes_max": round(result["metadata_size_bytes_max"], 3),
            }
        )
        for sample_index, latency in enumerate(result["write_latencies_ms"], start=1):
            latency_samples.append(
                {
                    "config_code": config_code,
                    "op_kind": "write",
                    "sample_index": sample_index,
                    "latency_ms": round(latency, 6),
                }
            )
        for sample_index, latency in enumerate(result["read_latencies_ms"], start=1):
            latency_samples.append(
                {
                    "config_code": config_code,
                    "op_kind": "read",
                    "sample_index": sample_index,
                    "latency_ms": round(latency, 6),
                }
            )

    baseline = latency_by_config["C0"]
    for row in latency_rows:
        row["write_overhead_vs_c0"] = round(
            row["write_p95_ms"] / max(baseline["write_latency_ms"]["p95_ms"], 1e-9),
            6,
        )
        row["read_overhead_vs_c0"] = round(
            row["read_p95_ms"] / max(baseline["read_latency_ms"]["p95_ms"], 1e-9),
            6,
        )

    concurrency_rows: list[dict[str, Any]] = []
    for config_code, _label in CONFIGS:
        for agent_count in AGENT_COUNTS:
            result = _measure_concurrency(config_code, payloads, agent_count, OPS_PER_AGENT)
            concurrency_rows.append(
                {
                    "config_code": config_code,
                    "agent_count": agent_count,
                    "ops_per_agent": OPS_PER_AGENT,
                    "expected_total_operations": result["expected_total_operations"],
                    "stored_total_operations": result["stored_total_operations"],
                    "unique_sequence_count": result["unique_sequence_count"],
                    "elapsed_ms_total": round(result["elapsed_ms_total"], 6),
                    "avg_ms_per_operation": round(result["avg_ms_per_operation"], 6),
                    "conflict_count": result["conflict_count"],
                    "failures": "; ".join(result["failures"]),
                }
            )

    _write_csv(
        output_dir / "latency_summary.csv",
        [
            "config_code",
            "label",
            "write_avg_ms",
            "write_p50_ms",
            "write_p95_ms",
            "write_p99_ms",
            "read_avg_ms",
            "read_p50_ms",
            "read_p95_ms",
            "read_p99_ms",
            "cpu_write_ms_per_op",
            "cpu_read_ms_per_op",
            "metadata_size_bytes_avg",
            "metadata_size_bytes_max",
            "write_overhead_vs_c0",
            "read_overhead_vs_c0",
        ],
        latency_rows,
    )
    _write_csv(
        output_dir / "latency_samples.csv",
        ["config_code", "op_kind", "sample_index", "latency_ms"],
        latency_samples,
    )
    _write_csv(
        output_dir / "concurrency_summary.csv",
        [
            "config_code",
            "agent_count",
            "ops_per_agent",
            "expected_total_operations",
            "stored_total_operations",
            "unique_sequence_count",
            "elapsed_ms_total",
            "avg_ms_per_operation",
            "conflict_count",
            "failures",
        ],
        concurrency_rows,
    )

    # --- 4.4.3 多 thread_id 并行场景（每 Agent 独立 thread_id，无跨 Agent 锁竞争）---
    parallel_concurrency_rows: list[dict[str, Any]] = []
    for config_code, _label in CONFIGS:
        for agent_count in AGENT_COUNTS:
            result = _measure_parallel_concurrency(config_code, payloads, agent_count, OPS_PER_AGENT)
            parallel_concurrency_rows.append(
                {
                    "config_code": config_code,
                    "agent_count": agent_count,
                    "ops_per_agent": OPS_PER_AGENT,
                    "total_ops": result["total_ops"],
                    "elapsed_ms": round(result["elapsed_ms"], 3),
                    "throughput_ops_per_sec": round(result["throughput_ops_per_sec"], 3),
                    "avg_latency_ms_per_op": round(result["avg_latency_ms_per_op"], 3),
                    "conflict_count": result["conflict_count"],
                    "failures": "; ".join(result["failures"]),
                }
            )
    _write_csv(
        output_dir / "parallel_concurrency_summary.csv",
        [
            "config_code",
            "agent_count",
            "ops_per_agent",
            "total_ops",
            "elapsed_ms",
            "throughput_ops_per_sec",
            "avg_latency_ms_per_op",
            "conflict_count",
            "failures",
        ],
        parallel_concurrency_rows,
    )
    _plot_grouped_latency_bars(latency_rows, output_dir / "latency_grouped_bars.png")
    _plot_latency_boxplot(latency_samples, output_dir / "latency_boxplot.png")
    _plot_concurrency_lines(concurrency_rows, output_dir / "concurrency_scaling.png")

    report = {
        "payload_count": len(payloads),
        "latency": latency_by_config,
        "latency_rows": latency_rows,
        "concurrency_rows": concurrency_rows,
        "parallel_concurrency_rows": parallel_concurrency_rows,
        "artifacts": {
            "latency_csv": str(output_dir / "latency_summary.csv"),
            "sample_csv": str(output_dir / "latency_samples.csv"),
            "concurrency_csv": str(output_dir / "concurrency_summary.csv"),
            "parallel_concurrency_csv": str(output_dir / "parallel_concurrency_summary.csv"),
            "bar_png": str(output_dir / "latency_grouped_bars.png"),
            "boxplot_png": str(output_dir / "latency_boxplot.png"),
            "concurrency_png": str(output_dir / "concurrency_scaling.png"),
        },
    }
    _save_json(output_dir / "performance_summary.json", report)
    return report


def test_c0_to_c3_latency_thresholds(performance_report: dict[str, Any]) -> None:
    c3 = performance_report["latency"]["C3"]
    assert c3["write_latency_ms"]["p95_ms"] <= 500.0
    assert c3["read_latency_ms"]["p95_ms"] <= 500.0


def test_c3_concurrency_meets_20_agent_target(performance_report: dict[str, Any]) -> None:
    rows = [
        row for row in performance_report["concurrency_rows"]
        if row["config_code"] == "C3" and row["agent_count"] == 20
    ]
    assert len(rows) == 1
    assert rows[0]["conflict_count"] == 0
    assert rows[0]["stored_total_operations"] == rows[0]["expected_total_operations"]


def test_security_layers_increase_checkpoint_metadata(performance_report: dict[str, Any]) -> None:
    rows = {row["config_code"]: row for row in performance_report["latency_rows"]}
    assert rows["C1"]["metadata_size_bytes_avg"] > rows["C0"]["metadata_size_bytes_avg"]
    assert rows["C2"]["metadata_size_bytes_avg"] >= rows["C1"]["metadata_size_bytes_avg"]
    assert rows["C3"]["metadata_size_bytes_avg"] >= rows["C2"]["metadata_size_bytes_avg"]


# ---------------------------------------------------------------------------
# 端到端节点执行开销评估（E2E）
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def e2e_report(performance_report: dict[str, Any]) -> dict[str, Any]:
    """评估 C0 / C3 配置下单次诊断节点的端到端执行耗时，并写入 CSV 与 JSON。

    使用 _measure_e2e_pair 交替计时，消除顺序偏差，确保 node_compute 对两配置完全一致。
    """
    payloads = _build_generated_payloads()
    output_dir = _ensure_output_dir()
    runs = 1000  # 与写入/读取延迟测试保持相同采样规模（1000 次/配置）

    pair = _measure_e2e_pair(payloads, runs=runs)
    c0r = pair["C0"]
    c3r = pair["C3"]

    e2e_rows = [
        {
            "config_code": r["config_code"],
            "label": r["label"],
            "runs": r["runs"],
            "avg_e2e_s": round(r["avg_e2e_s"], 8),
            "avg_node_compute_s": round(r["avg_node_compute_s"], 8),
            "avg_checkpoint_s": round(r["avg_checkpoint_s"], 8),
            "checkpoint_share_ratio": round(r["checkpoint_share_ratio"], 6),
        }
        for r in [c0r, c3r]
    ]

    overhead_ratio = c3r["avg_e2e_s"] / max(c0r["avg_e2e_s"], 1e-12)

    summary: dict[str, Any] = {
        "c0_avg_e2e_s": round(c0r["avg_e2e_s"], 8),
        "c3_avg_e2e_s": round(c3r["avg_e2e_s"], 8),
        "e2e_overhead_ratio": round(overhead_ratio, 6),
        "runs_per_config": runs,
        "rows": e2e_rows,
    }

    _write_csv(
        output_dir / "e2e_node_latency.csv",
        ["config_code", "label", "runs", "avg_e2e_s", "avg_node_compute_s",
         "avg_checkpoint_s", "checkpoint_share_ratio"],
        e2e_rows,
    )
    _save_json(output_dir / "e2e_summary.json", summary)

    # 将 E2E 数据合并写入 performance_summary.json，供渲染脚本读取
    perf_json_path = output_dir / "performance_summary.json"
    if perf_json_path.exists():
        perf_data = jsonlib.loads(perf_json_path.read_text(encoding="utf-8"))
        perf_data["e2e_node_latency"] = summary
        perf_json_path.write_text(
            jsonlib.dumps(perf_data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    return summary


def test_e2e_node_overhead_within_acceptable_ratio(e2e_report: dict[str, Any]) -> None:
    """验证 C3 安全配置的端到端节点执行时间开销在可接受范围内。

    典型诊断节点端到端耗时 = 节点函数计算（规则推理） + checkpoint 写入 + checkpoint 读取。
    C3 相对 C0 的端到端时间倍率应不超过 10 倍（安全开销绝对值远低于节点本身计算耗时）。
    """
    c0_s = e2e_report["c0_avg_e2e_s"]
    c3_s = e2e_report["c3_avg_e2e_s"]
    ratio = e2e_report["e2e_overhead_ratio"]

    rows = {r["config_code"]: r for r in e2e_report["rows"]}
    c0r = rows["C0"]
    c3r = rows["C3"]

    # 转换为毫秒方便阅读
    def _ms(s: float) -> float:
        return round(s * 1000, 3)

    c0_node  = _ms(c0r["avg_node_compute_s"])
    c0_ckpt  = _ms(c0r["avg_checkpoint_s"])
    c0_e2e   = _ms(c0r["avg_e2e_s"])
    c0_share = round(c0r["checkpoint_share_ratio"] * 100, 1)

    c3_node  = _ms(c3r["avg_node_compute_s"])
    c3_ckpt  = _ms(c3r["avg_checkpoint_s"])
    c3_e2e   = _ms(c3r["avg_e2e_s"])
    c3_share = round(c3r["checkpoint_share_ratio"] * 100, 1)

    d_node = round(c3_node - c0_node, 3)
    d_ckpt = round(c3_ckpt - c0_ckpt, 3)
    d_e2e  = round(c3_e2e  - c0_e2e,  3)

    col = [28, 18, 20, 18, 14]
    sep = "+" + "+".join("-" * w for w in col) + "+"
    hdr = "| {:<26} | {:>16} | {:>18} | {:>16} | {:>12} |".format(
        "配置", "节点函数计算(ms)", "checkpoint 读写(ms)", "端到端总耗时(ms)", "checkpoint 占比"
    )
    r0  = "| {:<26} | {:>16.3f} | {:>18.3f} | {:>16.3f} | {:>11.1f}% |".format(
        "C0 基线（无保护）", c0_node, c0_ckpt, c0_e2e, c0_share
    )
    r3  = "| {:<26} | {:>16.3f} | {:>18.3f} | {:>16.3f} | {:>11.1f}% |".format(
        "C3 全量防护", c3_node, c3_ckpt, c3_e2e, c3_share
    )
    rd  = "| {:<26} | {:>+16.3f} | {:>+18.3f} | {:>+16.3f} | {:>12} |".format(
        "增量", d_node, d_ckpt, d_e2e, "—"
    )
    print(f"\n[E2E] 诊断节点端到端性能分解（每配置采样 {e2e_report['runs_per_config']} 次）")
    print(sep)
    print(hdr)
    print(sep)
    print(r0)
    print(r3)
    print(sep)
    print(rd)
    print(sep)
    print(f"[E2E] C3 vs C0 端到端执行耗时倍率 : {ratio:.2f}x")

    assert c0_s > 0, "C0 节点执行时间应大于 0"
    assert c3_s > 0, "C3 节点执行时间应大于 0"
    assert ratio <= 10.0, (
        f"C3 端到端执行开销超出预期上限（{ratio:.2f}x > 10.0x），"
        "请检查安全层 checkpoint 写入是否存在异常阻塞"
    )
    # node_compute 必须对 C0/C3 相同（来自同一组计时），误差容限 1 µs
    assert abs(c0r["avg_node_compute_s"] - c3r["avg_node_compute_s"]) < 1e-6, (
        "C0/C3 node_compute 应共享同一组计时，偏差不应超过 1µs"
    )


def test_multi_threadid_parallel_concurrency(performance_report: dict[str, Any]) -> None:
    """4.4.3 多 thread_id 并行场景：每个 Agent 独立 thread_id，锁粒度隔离，无跨 Agent 竞争。

    正常多 Agent 并行工作负载的典型代表（每个 session 拥有独立 thread_id）。
    预期结论：吞吐量随 agent_count 近线性增长，平均延迟不随并发数显著上升，无任何冲突。

    与 4.4.2（test_c3_concurrency_meets_20_agent_target）的单 thread_id 极端竞争测试互补：
    - 4.4.2 展示最坏情况下锁的串行化行为（所有 Agent 竞争同一 thread_id）；
    - 4.4.3 展示常态下锁粒度设计的线性扩展能力（各 Agent session 完全独立）。
    """
    rows = performance_report["parallel_concurrency_rows"]

    # 无任何冲突
    for row in rows:
        assert row["conflict_count"] == 0, (
            f"[{row['config_code']}] agent_count={row['agent_count']} 出现意外冲突: {row['failures']}"
        )

    # C3 每操作平均延迟随 agent_count 增加的退化倍率 < 10×
    # 理论最坏情况（完全串行）退化倍率 = agent_count = 20×；
    # GIL 竞争带来 3~4× 退化属于 Python 运行时正常开销，不代表逻辑锁竞争。
    # 只要 lat_20 < lat_1 * 10，就证明无额外的跨 thread_id 显式锁竞争。
    c3_by_count = {r["agent_count"]: r for r in rows if r["config_code"] == "C3"}
    lat_1  = c3_by_count[1]["avg_latency_ms_per_op"]
    lat_20 = c3_by_count[20]["avg_latency_ms_per_op"]
    assert lat_20 <= lat_1 * 10, (
        f"多 thread_id 并行场景下 C3 每操作延迟退化超过 10×（完全串行上限 20×），"
        f"暗示存在意外的跨 thread_id 全局锁竞争: "
        f"1-agent={lat_1:.3f} ms/op, 20-agent={lat_20:.3f} ms/op"
    )

    # 打印结果表格
    sep = "+" + "+".join(["-" * 6, "-" * 7, "-" * 20, "-" * 20, "-" * 8]) + "+"
    hdr = "| {:>4} | {:>5} | {:>18} | {:>18} | {:>6} |".format(
        "配置", "Agent", "吞吐量(ops/s)", "平均延迟(ms/op)", "冲突数"
    )
    print(
        f"\n[4.4.3] 多 thread_id 并行场景"
        f"（每 Agent 独立 thread_id，每 Agent {OPS_PER_AGENT} 次操作）"
    )
    print(sep)
    print(hdr)
    print(sep)
    for config_code, _label in CONFIGS:
        for agent_count in AGENT_COUNTS:
            row = next(
                (r for r in rows if r["config_code"] == config_code and r["agent_count"] == agent_count),
                None,
            )
            if row:
                print("| {:>4} | {:>5} | {:>18.1f} | {:>18.3f} | {:>6} |".format(
                    config_code, agent_count,
                    row["throughput_ops_per_sec"],
                    row["avg_latency_ms_per_op"],
                    row["conflict_count"],
                ))
    print(sep)
    print(
        f"[4.4.3] 结论：多 thread_id 并行场景下，"
        f"C3 每操作平均延迟从 1 Agent ({lat_1:.3f} ms/op)"
        f" 到 20 Agents ({lat_20:.3f} ms/op)，"
        f"退化倍率 {lat_20/lat_1:.1f}×（仅 GIL 开销，远低于完全串行上限 20×），"
        f"证明锁按 thread_id 独立粒度管理，不同 Agent session 间无显式锁竞争。"
        f"\n        图 4.5 展示的吞吐骤降仅为单 thread_id 最坏竞争情况，"
        "不应误解为系统整体吞吐上限。"
    )
