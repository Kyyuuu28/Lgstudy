from __future__ import annotations

import csv
import json as jsonlib
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS", "DejaVu Sans"],
    "axes.unicode_minus": False,
})
import pytest

from src.benchmarking.security_performance import (
    DEFAULT_BENCHMARK_ROOT,
    benchmark_single_tamper_scenario,
    build_checkpoint,
    build_config,
    load_multi_agent_payloads,
    load_tamper_scenarios,
)
from src.core import SafeMemorySaver
from src.tamper_proof import HashMismatchError


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "data" / "system_test_outputs" / "tamper_scenarios"
def _generated_traffic_payload() -> dict[str, Any]:
    payloads = load_multi_agent_payloads(DEFAULT_BENCHMARK_ROOT, sample_limit=1)
    if not payloads:
        raise AssertionError("真实 benchmark 目录中未找到 multi-agent payload")
    return payloads[0]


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


def _render_detection_heatmap(rows: list[dict[str, Any]], output_path: Path) -> None:
    matrix = [
        [1 if row["original_valid"] else 0, 1 if row["tamper_detected"] else 0]
        for row in rows
    ]
    labels = [row["scenario_label"] for row in rows]

    fig, ax = plt.subplots(figsize=(8, 10))
    image = ax.imshow(matrix, cmap="YlGn", vmin=0, vmax=1, aspect="auto")
    ax.set_xticks([0, 1], labels=["Original Valid", "Tamper Detected"])
    ax.set_yticks(range(len(labels)), labels=labels)
    ax.set_title("Tamper Detection Matrix")
    for row_index, row in enumerate(matrix):
        for col_index, value in enumerate(row):
            ax.text(col_index, row_index, str(value), ha="center", va="center", color="black")
    fig.colorbar(image, ax=ax, fraction=0.046, pad=0.04)
    fig.tight_layout()
    fig.savefig(output_path, dpi=180)
    plt.close(fig)


def _render_latency_distribution(rows: list[dict[str, Any]], output_path: Path) -> None:
    latencies = [row["tampered_detection_time_ms"] for row in rows]
    ordered = sorted(latencies)
    cdf_y = [(index + 1) / len(ordered) for index in range(len(ordered))]

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
    axes[0].hist(latencies, bins=min(10, len(latencies)), color="#0f766e", edgecolor="white")
    axes[0].set_xlabel("检测时延 / ms")
    axes[0].set_ylabel("场景数量")

    axes[1].plot(ordered, cdf_y, color="#b45309", linewidth=2)
    axes[1].set_xlabel("检测时延 / ms")
    axes[1].set_ylabel("累积概率")
    axes[1].grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig(output_path, dpi=180)
    plt.close(fig)


@pytest.fixture(scope="module")
def tamper_report() -> dict[str, Any]:
    scenarios = load_tamper_scenarios(DEFAULT_BENCHMARK_ROOT)
    rows: list[dict[str, Any]] = []

    for index, scenario in enumerate(scenarios, start=1):
        result = benchmark_single_tamper_scenario(scenario)
        rows.append(
            {
                "scenario_label": f"T{index:02d}",
                "scenario_id": result["scenario_id"],
                "tamper_name": result["tamper_name"],
                "target_kind": result["target_kind"],
                "original_valid": result["original_valid"],
                "tamper_detected": result["tamper_detected"],
                "original_verification_time_ms": round(result["original_verification_time_ms"], 6),
                "tampered_detection_time_ms": round(result["tampered_detection_time_ms"], 6),
            }
        )

    accuracy = sum(1 for row in rows if row["original_valid"] and row["tamper_detected"]) / len(rows)
    max_latency = max(row["tampered_detection_time_ms"] for row in rows)
    output_dir = _ensure_output_dir()
    _write_csv(
        output_dir / "tamper_results.csv",
        [
            "scenario_label",
            "scenario_id",
            "tamper_name",
            "target_kind",
            "original_valid",
            "tamper_detected",
            "original_verification_time_ms",
            "tampered_detection_time_ms",
        ],
        rows,
    )
    _render_detection_heatmap(rows, output_dir / "tamper_detection_heatmap.png")
    _render_latency_distribution(rows, output_dir / "tamper_latency_distribution.png")

    report = {
        "scenario_count": len(rows),
        "accuracy": accuracy,
        "max_tampered_detection_time_ms": max_latency,
        "results": rows,
        "artifacts": {
            "csv": str(output_dir / "tamper_results.csv"),
            "heatmap_png": str(output_dir / "tamper_detection_heatmap.png"),
            "latency_png": str(output_dir / "tamper_latency_distribution.png"),
        },
    }
    _save_json(output_dir / "tamper_summary.json", report)
    return report


def test_tamper_scenarios_cover_all_20_vectors(tamper_report: dict[str, Any]) -> None:
    rows = tamper_report["results"]
    assert tamper_report["scenario_count"] == 20
    assert [row["scenario_label"] for row in rows] == [f"T{index:02d}" for index in range(1, 21)]


def test_tamper_detection_accuracy_and_latency(tamper_report: dict[str, Any]) -> None:
    rows = tamper_report["results"]
    assert all(row["original_valid"] for row in rows)
    assert all(row["tamper_detected"] for row in rows)
    assert tamper_report["accuracy"] == pytest.approx(1.0)
    assert tamper_report["max_tampered_detection_time_ms"] < 100.0


def test_safe_memory_saver_rejects_direct_payload_edit() -> None:
    payload = _generated_traffic_payload()
    saver = SafeMemorySaver(secret_key="tamper-direct-key", strict_mode=True)
    config = build_config("tamper-direct-thread", actor_id="tamper-tester")
    checkpoint = build_checkpoint(payload, "1")
    result_config = saver.put(
        config,
        checkpoint,
        metadata={"source": "tamper-direct-test"},
        new_versions={"payload": "1"},
    )

    thread_id = result_config["configurable"]["thread_id"]
    checkpoint_id = result_config["configurable"]["checkpoint_id"]
    serialized_checkpoint, serialized_metadata, parent = saver.storage[thread_id][""][checkpoint_id]
    metadata_data = saver.serde.loads_typed(serialized_metadata)
    metadata_data["data_hash"] = "0" * 64
    saver.storage[thread_id][""][checkpoint_id] = (
        serialized_checkpoint,
        saver.serde.dumps_typed(metadata_data),
        parent,
    )

    with pytest.raises(HashMismatchError):
        saver.get_tuple(result_config)
