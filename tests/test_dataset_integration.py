from __future__ import annotations

import csv
import json as jsonlib
import shutil
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pytest

from src.benchmarking.security_performance import DEFAULT_BENCHMARK_ROOT


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "data" / "system_test_outputs" / "dataset_integration"


def _read_json(path: Path) -> dict[str, Any]:
    return jsonlib.loads(path.read_text(encoding="utf-8"))


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _save_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(jsonlib.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _latest_real_run_dir(benchmark_root: Path) -> Path | None:
    candidates = sorted((benchmark_root / "petclinic_runs").glob("*/traffic_dataset/traffic_summary.json"))
    if not candidates:
        return None
    return candidates[-1].parents[1]


def _resolve_real_artifacts(manifest: dict[str, Any]) -> tuple[Path, Path, Path]:
    petclinic = manifest["petclinic"]
    traffic_dataset_dir_value = petclinic.get("traffic_dataset_dir")
    traffic_summary_path_value = petclinic.get("traffic_summary_path")
    dataset_dir_value = petclinic.get("dataset_dir")

    if traffic_dataset_dir_value and traffic_summary_path_value and dataset_dir_value:
        traffic_dataset_dir = Path(traffic_dataset_dir_value)
        traffic_summary_path = Path(traffic_summary_path_value)
        dataset_dir = Path(dataset_dir_value)
        if traffic_summary_path.exists() and traffic_dataset_dir.exists() and dataset_dir.exists():
            return traffic_dataset_dir, traffic_summary_path, dataset_dir

    run_dir = _latest_real_run_dir(DEFAULT_BENCHMARK_ROOT)
    if run_dir is None:
        pytest.skip("当前 benchmark 尚未生成真实 traffic_dataset，请先运行 scripts/run_petclinic_benchmark.py")

    traffic_dataset_dir = run_dir / "traffic_dataset"
    traffic_summary_path = traffic_dataset_dir / "traffic_summary.json"
    dataset_dir = run_dir / "dataset"
    if not traffic_summary_path.exists():
        pytest.skip("当前 benchmark run 缺少 traffic_summary.json，请先重跑真实 Petclinic benchmark")
    return traffic_dataset_dir, traffic_summary_path, dataset_dir


def _plot_dataset_groups(group_rows: list[dict[str, Any]], output_path: Path) -> None:
    labels = [row["scenario_code"] for row in group_rows]
    ok_counts = [row["ok_count"] for row in group_rows]
    fail_counts = [row["fail_count"] for row in group_rows]

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.bar(labels, ok_counts, label="Successful Requests", color="#0f766e")
    ax.bar(labels, fail_counts, bottom=ok_counts, label="Failed Requests", color="#b45309")
    ax.set_title("Real Traffic Dataset Composition")
    ax.set_ylabel("Request Count")
    ax.legend()
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(output_path, dpi=180)
    plt.close(fig)


@pytest.fixture(scope="module")
def dataset_report() -> dict[str, Any]:
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    manifest = _read_json(DEFAULT_BENCHMARK_ROOT / "manifest.json")
    traffic_dataset_dir, traffic_summary_path, dataset_dir = _resolve_real_artifacts(manifest)
    traffic_summary = _read_json(traffic_summary_path)

    traffic_group_rows: list[dict[str, Any]] = []
    for group_summary in traffic_summary["groups"]:
        scenario_name = group_summary["scenario"]
        traffic_group_rows.append(
            {
                "scenario_code": scenario_name.split("_")[0],
                "scenario": scenario_name,
                "group_id": group_summary["group_id"],
                "total_requests": group_summary["total_requests"],
                "ok_count": group_summary["ok_count"],
                "fail_count": group_summary["fail_count"],
                "memory_entries": group_summary["memory_entries"],
                "latency_mean_ms": group_summary["latency_mean_ms"],
                "latency_max_ms": group_summary["latency_max_ms"],
            }
        )

    _write_csv(
        OUTPUT_DIR / "real_groups.csv",
        [
            "scenario_code",
            "scenario",
            "group_id",
            "total_requests",
            "ok_count",
            "fail_count",
            "memory_entries",
            "latency_mean_ms",
            "latency_max_ms",
        ],
        traffic_group_rows,
    )
    _plot_dataset_groups(traffic_group_rows, OUTPUT_DIR / "dataset_group_distribution.png")

    component_rows = []
    for component in ["sessions", "logs", "diagnoses", "repairs"]:
        component_rows.append(
            {
                "component": component,
                "file_count": len(list((dataset_dir / component).glob("*.json"))),
            }
        )
    _write_csv(OUTPUT_DIR / "real_dataset_components.csv", ["component", "file_count"], component_rows)

    multi_agent_manifest = _read_json(DEFAULT_BENCHMARK_ROOT / "multi_agent_tasks" / "manifest.json")
    report = {
        "traffic_summary": traffic_summary,
        "traffic_groups": traffic_group_rows,
        "real_benchmark_manifest": manifest,
        "real_dataset_components": component_rows,
        "multi_agent_manifest": multi_agent_manifest,
        "resolved_paths": {
            "traffic_dataset_dir": str(traffic_dataset_dir),
            "traffic_summary_path": str(traffic_summary_path),
            "dataset_dir": str(dataset_dir),
        },
        "artifacts": {
            "traffic_csv": str(OUTPUT_DIR / "real_groups.csv"),
            "component_csv": str(OUTPUT_DIR / "real_dataset_components.csv"),
            "stacked_bar_png": str(OUTPUT_DIR / "dataset_group_distribution.png"),
        },
    }
    _save_json(OUTPUT_DIR / "dataset_summary.json", report)
    return report


def test_real_traffic_groups_cover_d01_to_d05(dataset_report: dict[str, Any]) -> None:
    rows = dataset_report["traffic_groups"]
    assert [row["scenario_code"] for row in rows] == ["D01", "D02", "D03", "D04", "D05"]
    assert all(row["total_requests"] >= 100 for row in rows)
    assert all((row["ok_count"] + row["fail_count"]) == row["total_requests"] for row in rows)


def test_real_traffic_dataset_materializes_sessions_and_logs(dataset_report: dict[str, Any]) -> None:
    traffic_dataset_dir = Path(dataset_report["resolved_paths"]["traffic_dataset_dir"])
    session_files = list((traffic_dataset_dir / "dataset" / "sessions").glob("*.json"))
    log_files = list((traffic_dataset_dir / "dataset" / "logs").glob("*.json"))
    raw_response_dirs = [path for path in (traffic_dataset_dir / "raw_responses").iterdir() if path.is_dir()]

    assert len(session_files) == 5
    assert len(log_files) == 5
    assert len(raw_response_dirs) == 5
    assert dataset_report["traffic_summary"]["total_requests"] >= 500


def test_real_benchmark_dataset_and_multi_agent_manifests_are_complete(dataset_report: dict[str, Any]) -> None:
    manifest = dataset_report["real_benchmark_manifest"]
    multi_agent_manifest = dataset_report["multi_agent_manifest"]
    component_rows = dataset_report["real_dataset_components"]

    assert manifest["petclinic"]["status"] in {"completed", "reused"}
    assert all(row["file_count"] >= 10 for row in component_rows)
    assert dataset_report["traffic_summary"]["total_requests"] >= 500
    assert multi_agent_manifest["group_count"] == 5
    assert all(group["memory_count"] >= 100 for group in multi_agent_manifest["groups"])
