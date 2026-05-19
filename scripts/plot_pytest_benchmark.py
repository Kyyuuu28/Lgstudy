from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt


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
SECONDARY_COLOR = "#b55d3d"
SUCCESS_COLOR = "#3f6c51"
FAIL_COLOR = "#a64b4b"


def apply_paper_axis_style(axis) -> None:
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    axis.spines["left"].set_color("#4b5563")
    axis.spines["bottom"].set_color("#4b5563")
    axis.tick_params(axis="both", labelsize=10)


def read_benchmark_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def extract_chart_entries(report: dict[str, Any], chart_name: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for benchmark in report.get("benchmarks", []):
        extra_info = benchmark.get("extra_info") or {}
        if extra_info.get("chart") == chart_name:
            entries.append({"stats": benchmark.get("stats", {}), "extra_info": extra_info, "name": benchmark.get("name", "")})
    return entries


def _sorted_latency_entries(report: dict[str, Any]) -> list[dict[str, Any]]:
    entries = extract_chart_entries(report, "latency")
    return sorted(entries, key=lambda item: int(item["extra_info"]["sample_limit"]))


def plot_latency(report: dict[str, Any], output_dir: Path) -> Path:
    entries = _sorted_latency_entries(report)
    sample_limits = [int(item["extra_info"]["sample_limit"]) for item in entries]

    fig, axes = plt.subplots(2, 1, figsize=(10.8, 7.0), sharex=True)
    metric_specs = [
        ("write_latency_ms", axes[0], "写入时间 (ms)"),
        ("read_latency_ms", axes[1], "读取时间 (ms)"),
    ]
    x_positions = list(range(len(sample_limits)))
    bar_width = 0.34

    for metric_key, axis, ylabel in metric_specs:
        baseline_values = [item["extra_info"]["baseline"][metric_key]["avg_ms"] for item in entries]
        secure_values = [item["extra_info"]["secure"][metric_key]["avg_ms"] for item in entries]
        baseline_std = [item["extra_info"]["baseline"][metric_key]["stddev_ms"] for item in entries]
        secure_std = [item["extra_info"]["secure"][metric_key]["stddev_ms"] for item in entries]

        baseline_bars = axis.bar(
            [position - bar_width / 2 for position in x_positions],
            baseline_values,
            width=bar_width,
            color=PRIMARY_COLOR,
            alpha=0.88,
            label="无防篡改",
            yerr=baseline_std,
            capsize=4,
            edgecolor="#475569",
            linewidth=0.5,
        )
        secure_bars = axis.bar(
            [position + bar_width / 2 for position in x_positions],
            secure_values,
            width=bar_width,
            color=SECONDARY_COLOR,
            alpha=0.88,
            label="有防篡改",
            yerr=secure_std,
            capsize=4,
            edgecolor="#475569",
            linewidth=0.5,
        )

        apply_paper_axis_style(axis)
        axis.set_ylabel(ylabel)
        axis.grid(True, axis="y", alpha=0.65)
        axis.set_xticks(x_positions)
        axis.set_xticklabels([str(limit) for limit in sample_limits])
        axis.legend(frameon=False, fontsize=10, loc="upper left")

        for bars in (baseline_bars, secure_bars):
            for bar in bars:
                axis.text(
                    bar.get_x() + bar.get_width() / 2,
                    bar.get_height(),
                    f"{bar.get_height():.3f}",
                    ha="center",
                    va="bottom",
                    fontsize=8,
                    color="#334155",
                )

    axes[-1].set_xlabel("数据量")
    fig.tight_layout(pad=1.0, h_pad=1.2)
    output_path = output_dir / "figure_1_latency_comparison.png"
    fig.savefig(output_path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return output_path


def plot_hash_overhead(report: dict[str, Any], output_dir: Path) -> Path:
    entries = sorted(extract_chart_entries(report, "hash-overhead"), key=lambda item: int(item["extra_info"]["sample_limit"]))
    data_sizes = [int(item["extra_info"]["raw_payload_bytes_total"]) for item in entries]
    baseline_values = [float(item["extra_info"]["baseline_serialization_cpu_ms_total"]) for item in entries]
    hash_values = [
        float(item["extra_info"].get("hash_operation_ms_total", 0.0))
        or float(item["extra_info"].get("wrap_cpu_ms_total", 0.0)) + float(item["extra_info"].get("verify_cpu_ms_total", 0.0))
        for item in entries
    ]

    fig, axis = plt.subplots(figsize=(8.6, 4.8))
    axis.plot(data_sizes, baseline_values, marker="o", markersize=5, linewidth=2.2, color=PRIMARY_COLOR, label="原始操作")
    axis.plot(data_sizes, hash_values, marker="s", markersize=5, linewidth=2.2, color=SECONDARY_COLOR, label="加 hash 操作")
    apply_paper_axis_style(axis)
    axis.set_xlabel("数据大小 (bytes)")
    axis.set_ylabel("时间 (ms)")
    axis.grid(True, axis="y", alpha=0.65)
    axis.legend(frameon=False, fontsize=10, loc="best")

    output_path = output_dir / "figure_2_hash_overhead.png"
    fig.savefig(output_path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return output_path


def plot_tamper_detection(report: dict[str, Any], output_dir: Path) -> Path:
    entries = extract_chart_entries(report, "tamper-types")
    entries.sort(key=lambda item: item["extra_info"]["scenario_id"])
    labels = [item["extra_info"]["tamper_name"] for item in entries]
    mean_values = [float(item["stats"].get("mean", item["extra_info"]["tampered_detection_time_ms"])) * 1000 for item in entries]
    detected_values = [bool(item["extra_info"]["tamper_detected"]) for item in entries]
    colors = [SUCCESS_COLOR if detected else FAIL_COLOR for detected in detected_values]

    fig, axis = plt.subplots(figsize=(15.5, 5.6))
    x_positions = list(range(len(labels)))
    axis.plot(x_positions, mean_values, color=PRIMARY_COLOR, linewidth=1.8, alpha=0.9)
    axis.scatter(x_positions, mean_values, c=colors, s=38, zorder=3, edgecolors="#475569", linewidths=0.5)
    apply_paper_axis_style(axis)
    axis.set_xlabel("篡改类型")
    axis.set_ylabel("检测时间 (ms)")
    axis.set_xticks(x_positions)
    axis.set_xticklabels(labels, rotation=45, ha="right")
    axis.grid(True, axis="y", alpha=0.65)

    for x_position, value, detected in zip(x_positions, mean_values, detected_values):
        axis.text(
            x_position,
            value,
            "成功" if detected else "失败",
            ha="center",
            va="bottom",
            fontsize=8,
            color="#334155",
        )

    output_path = output_dir / "figure_3_tamper_detection.png"
    fig.savefig(output_path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="从 pytest-benchmark JSON 生成性能测试图片")
    parser.add_argument("--input", required=True, help="pytest-benchmark JSON 文件路径")
    parser.add_argument("--output-dir", required=True, help="图片输出目录")
    args = parser.parse_args()

    input_path = Path(args.input).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    report = read_benchmark_json(input_path)
    outputs = {
        "latency": str(plot_latency(report, output_dir)),
        "hash_overhead": str(plot_hash_overhead(report, output_dir)),
        "tamper_detection": str(plot_tamper_detection(report, output_dir)),
    }
    print(json.dumps(outputs, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())