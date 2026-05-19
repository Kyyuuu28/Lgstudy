from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
from pathlib import Path

import matplotlib.pyplot as plt


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data" / "benchmark_suite_real" / "locust_reports"
CONCURRENCY_LEVELS = list(range(1, 11))
PYTHON_EXE = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
TARGET_REQUEST_NAME = "POST /api/diagnose"


plt.rcParams["font.family"] = ["Times New Roman", "SimSun", "STSong", "Songti SC", "Noto Serif CJK SC", "DejaVu Serif"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.facecolor"] = "white"
plt.rcParams["axes.facecolor"] = "white"
plt.rcParams["axes.edgecolor"] = "#4b5563"
plt.rcParams["axes.linewidth"] = 0.8
plt.rcParams["xtick.color"] = "#374151"
plt.rcParams["ytick.color"] = "#374151"
plt.rcParams["grid.color"] = "#d1d5db"
plt.rcParams["grid.linestyle"] = "--"
plt.rcParams["grid.linewidth"] = 0.7


PRIMARY_COLOR = "#1d4e89"
TEXT_COLOR = "#374151"
GRID_COLOR = "#d9dee7"
SPINE_COLOR = "#5b6574"


def apply_paper_axis_style(axis, *, hide_right: bool = True) -> None:
    axis.spines["top"].set_visible(False)
    axis.spines["left"].set_color(SPINE_COLOR)
    axis.spines["bottom"].set_color(SPINE_COLOR)
    axis.tick_params(axis="both", labelsize=10)
    if hide_right:
        axis.spines["right"].set_visible(False)
    else:
        axis.spines["right"].set_color(SPINE_COLOR)


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    for encoding in ("utf-8-sig", "gbk"):
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                return list(csv.DictReader(handle))
        except UnicodeDecodeError:
            continue
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        return list(csv.DictReader(handle))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="批量运行 Locust 并生成接口并发视角图表")
    parser.add_argument("--host", default="http://127.0.0.1:8000", help="被测 API Host")
    parser.add_argument("--run-time", default="20s", help="每档并发的持续时间")
    parser.add_argument("--spawn-rate", type=float, default=2.0, help="Locust spawn rate")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="结果输出目录")
    parser.add_argument("--request-name", default=TARGET_REQUEST_NAME, help="用于汇总和绘图的目标请求名称")
    parser.add_argument("--plot-only", action="store_true", help="仅从现有 CSV 汇总 JSON 并生成图表")
    return parser.parse_args()


def _read_stats_csv(path: Path, request_name: str) -> dict[str, str]:
    rows = _read_csv_rows(path)
    for row in rows:
        if row.get("Name") == request_name:
            return row
    for row in rows:
        if row.get("Name") == "Aggregated":
            raise RuntimeError(f"未在 {path} 找到目标请求 {request_name}，仅存在 Aggregated 行")
    raise RuntimeError(f"未在 {path} 找到目标请求 {request_name}")


def _read_failures_csv(path: Path) -> tuple[int, int]:
    rows = _read_csv_rows(path)
    total_failures = 0
    conflict_failures = 0
    for row in rows:
        occurrences = int(float(row.get("Occurrences", 0) or 0))
        total_failures += occurrences
        if "conflict:" in (row.get("Error") or ""):
            conflict_failures += occurrences
    return total_failures, conflict_failures


def run_single_level(host: str, users: int, spawn_rate: float, run_time: str, output_dir: Path, request_name: str) -> dict[str, float | int | bool | str]:
    level_dir = output_dir / f"users_{users}"
    level_dir.mkdir(parents=True, exist_ok=True)
    csv_prefix = level_dir / "locust"
    command = [
        str(PYTHON_EXE if PYTHON_EXE.exists() else "python"),
        "-m",
        "locust",
        "-f",
        str(PROJECT_ROOT / "locustfile.py"),
        "--host",
        host,
        "--headless",
        "-u",
        str(users),
        "-r",
        str(spawn_rate),
        "--run-time",
        run_time,
        "--only-summary",
        "--csv",
        str(csv_prefix),
    ]
    env = os.environ.copy()
    env["LOCUST_SHARED_SESSION_MODE"] = "0"
    env["LOCUST_TASK_MODE"] = "diagnose-only"
    subprocess.run(command, cwd=str(PROJECT_ROOT), check=True, env=env)

    stats_row = _read_stats_csv(level_dir / "locust_stats.csv", request_name)
    total_failures, conflict_failures = _read_failures_csv(level_dir / "locust_failures.csv")
    request_count = int(float(stats_row["Request Count"]))
    failure_count = int(float(stats_row["Failure Count"]))
    avg_response_time_ms = float(stats_row["Average Response Time"])
    error_rate = (failure_count / request_count) if request_count else 0.0
    success_rate = 1.0 - error_rate
    return {
        "users": users,
        "request_name": request_name,
        "request_count": request_count,
        "failure_count": failure_count,
        "avg_response_time_ms": avg_response_time_ms,
        "error_rate": error_rate,
        "success_rate": success_rate,
        "conflict_count": conflict_failures,
        "has_conflict": conflict_failures > 0,
        "total_failures_logged": total_failures,
    }


def collect_existing_results(output_dir: Path, request_name: str) -> list[dict[str, float | int | bool | str]]:
    results: list[dict[str, float | int | bool | str]] = []
    for users in CONCURRENCY_LEVELS:
        level_dir = output_dir / f"users_{users}"
        stats_row = _read_stats_csv(level_dir / "locust_stats.csv", request_name)
        total_failures, conflict_failures = _read_failures_csv(level_dir / "locust_failures.csv")
        request_count = int(float(stats_row["Request Count"]))
        failure_count = int(float(stats_row["Failure Count"]))
        avg_response_time_ms = float(stats_row["Average Response Time"])
        error_rate = (failure_count / request_count) if request_count else 0.0
        success_rate = 1.0 - error_rate if request_count else 0.0
        results.append(
            {
                "users": users,
                "request_name": request_name,
                "request_count": request_count,
                "failure_count": failure_count,
                "avg_response_time_ms": avg_response_time_ms,
                "error_rate": error_rate,
                "success_rate": success_rate,
                "conflict_count": conflict_failures,
                "has_conflict": conflict_failures > 0,
                "total_failures_logged": total_failures,
            }
        )
    return results


def plot_combined(results: list[dict[str, float | int | bool]], output_dir: Path) -> Path:
    users = [int(item["users"]) for item in results]
    latencies = [float(item["avg_response_time_ms"]) for item in results]
    latency_label_offsets = [16 if index % 2 == 0 else 28 for index in range(len(users))]

    fig, axis = plt.subplots(figsize=(9.2, 5.2))

    latency_line = axis.plot(
        users,
        latencies,
        marker="o",
        markersize=6.2,
        linewidth=2.4,
        color=PRIMARY_COLOR,
        markerfacecolor="white",
        markeredgewidth=1.4,
        zorder=3,
    )[0]

    axis.set_xlabel("并发 Agent 数")
    axis.set_ylabel("平均响应时间 (ms)", color=TEXT_COLOR)
    axis.set_xticks(users)
    axis.set_xlim(min(users) - 0.6, max(users) + 0.6)
    axis.set_ylim(0, max(latencies) * 1.16 if latencies else 1.0)
    axis.grid(True, axis="y", color=GRID_COLOR, alpha=0.9)
    axis.tick_params(axis="x", colors=TEXT_COLOR)
    axis.tick_params(axis="y", colors=TEXT_COLOR)
    apply_paper_axis_style(axis)

    for user, latency, offset in zip(users, latencies, latency_label_offsets):
        axis.annotate(
            f"{latency:.0f}",
            xy=(user, latency),
            xytext=(0, offset),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8.5,
            color=PRIMARY_COLOR,
        )

    axis.legend([latency_line], ["平均响应时间"], loc="upper center", bbox_to_anchor=(0.5, 1.03), frameon=False, fontsize=9, handlelength=2.2)

    output_path = output_dir / "figure_locust_concurrency_combined.png"
    fig.savefig(output_path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return output_path


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    if args.plot_only:
        results = collect_existing_results(output_dir, args.request_name)
    else:
        results = [run_single_level(args.host, users, args.spawn_rate, args.run_time, output_dir, args.request_name) for users in CONCURRENCY_LEVELS]
    summary = {
        "host": args.host,
        "run_time": args.run_time,
        "spawn_rate": args.spawn_rate,
        "request_name": args.request_name,
        "results": results,
    }
    summary_path = output_dir / "locust_concurrency_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    figures = {"combined": str(plot_combined(results, output_dir))}
    print(json.dumps({"summary": str(summary_path), "figures": figures}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())