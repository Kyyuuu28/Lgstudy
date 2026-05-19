from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Patch, Rectangle
from matplotlib.ticker import MaxNLocator


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SYSTEM_OUTPUT_ROOT = PROJECT_ROOT / "data" / "system_test_outputs"
PERFORMANCE_JSON = SYSTEM_OUTPUT_ROOT / "performance_benchmark" / "performance_summary.json"
TAMPER_JSON = SYSTEM_OUTPUT_ROOT / "tamper_scenarios" / "tamper_summary.json"
DATASET_JSON = SYSTEM_OUTPUT_ROOT / "dataset_integration" / "dataset_summary.json"
FIGURE_OUTPUT_DIR = SYSTEM_OUTPUT_ROOT / "paper_figures"

PAPER_STYLE = {
    "font.family": "sans-serif",
    "font.sans-serif": ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS", "DejaVu Sans"],
    "axes.unicode_minus": False,
    "font.size": 10.5,
    "axes.titlesize": 12.5,
    "axes.labelsize": 10.5,
    "xtick.labelsize": 9.5,
    "ytick.labelsize": 9.5,
    "legend.fontsize": 9.5,
    "figure.titlesize": 14,
    "savefig.dpi": 300,
}

CONFIG_ORDER = ["C0", "C1", "C2", "C3"]
CONFIG_LABELS = {
    "C0": "C0 基线",
    "C1": "C1 SHA-256",
    "C2": "C2 SHA-256 + HMAC",
    "C3": "C3 SHA-256 + HMAC + RBAC",
}
CONFIG_COLORS = {
    "C0": "#6b7280",
    "C1": "#7a958f",
    "C2": "#b2a07d",
    "C3": "#9a7f77",
}
CONFIG_HATCHES = {
    "C0": "",
    "C1": "///",
    "C2": "...",
    "C3": "xx",
}
LAYER_STYLES = {
    "SHA-256": {"color": "#9aaea8", "hatch": "///"},
    "HMAC": {"color": "#c7ba9a", "hatch": "..."},
    "链式哈希": {"color": "#aab8c8", "hatch": "xx"},
    "访问控制": {"color": "#b89f97", "hatch": "\\\\"},
}
DATASET_SEGMENT_STYLES = {
    "validated": {"color": "#7a958f", "hatch": "///", "label": "通过验证条目"},
    "tamper": {"color": "#b2a07d", "hatch": "...", "label": "篡改后被检出条目"},
    "failed": {"color": "#9a7f77", "hatch": "xx", "label": "加载失败条目"},
}
LAYER_ORDER = ["SHA-256", "HMAC", "链式哈希", "访问控制"]
LAYER_CODE = {
    "SHA-256": "SHA",
    "HMAC": "HMAC",
    "链式哈希": "CHAIN",
    "访问控制": "RBAC",
}


plt.rcParams.update(PAPER_STYLE)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _ensure_output_dir() -> Path:
    FIGURE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return FIGURE_OUTPUT_DIR


def _percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = ratio * (len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _plot_performance_grouped_bars(performance: dict[str, Any], output_path: Path) -> None:
    latency_rows = {row["config_code"]: row for row in performance["latency_rows"]}
    percentile_names = ["p50", "p95", "p99"]
    positions = list(range(len(percentile_names)))
    width = 0.18

    fig, axes = plt.subplots(
        2,
        2,
        figsize=(14.2, 7.6),
        sharex="col",
        gridspec_kw={"height_ratios": [3.3, 1.2], "hspace": 0.05},
        constrained_layout=True,
    )
    for column_index, prefix in enumerate([
        "write",
        "read",
    ]):
        top_axis = axes[0][column_index]
        bottom_axis = axes[1][column_index]
        all_values: list[float] = []
        baseline_values = [latency_rows["C0"][f"{prefix}_{percentile}_ms"] for percentile in percentile_names]
        secure_values = [
            latency_rows[config_code][f"{prefix}_{percentile}_ms"]
            for config_code in CONFIG_ORDER[1:]
            for percentile in percentile_names
        ]

        for config_index, config_code in enumerate(CONFIG_ORDER):
            offset = (config_index - 1.5) * width
            values = [latency_rows[config_code][f"{prefix}_{percentile}_ms"] for percentile in percentile_names]
            bar_kwargs = {
                "width": width,
                "label": CONFIG_LABELS[config_code],
                "color": CONFIG_COLORS[config_code],
                "edgecolor": "#3f3f46",
                "linewidth": 0.8,
                "hatch": CONFIG_HATCHES[config_code],
            }
            top_axis.bar([pos + offset for pos in positions], values, **bar_kwargs)
            bottom_axis.bar([pos + offset for pos in positions], values, **bar_kwargs)
            all_values.extend(values)

        top_axis.grid(axis="y", alpha=0.25)
        top_axis.spines["bottom"].set_visible(False)
        top_axis.spines["top"].set_visible(False)
        top_axis.spines["right"].set_visible(False)
        top_axis.tick_params(axis="x", which="both", bottom=False, labelbottom=False)

        bottom_axis.grid(axis="y", alpha=0.25)
        bottom_axis.spines["top"].set_visible(False)
        bottom_axis.spines["right"].set_visible(False)
        bottom_axis.set_xticks(positions, labels=[name.upper() for name in percentile_names])
        bottom_axis.set_ylabel("时延 / ms")

        top_axis.set_ylim(min(secure_values) * 0.78, max(all_values) * 1.12)
        bottom_axis.set_ylim(0, max(baseline_values) * 2.4)
        top_axis.yaxis.set_major_locator(MaxNLocator(nbins=5))
        bottom_axis.yaxis.set_major_locator(MaxNLocator(nbins=4))

        diagonal_kwargs = {"marker": [(-1, -1), (1, 1)], "markersize": 8, "linestyle": "none", "color": "#52525b", "mec": "#52525b", "mew": 1, "clip_on": False}
        top_axis.plot([0, 1], [0, 0], transform=top_axis.transAxes, **diagonal_kwargs)
        bottom_axis.plot([0, 1], [1, 1], transform=bottom_axis.transAxes, **diagonal_kwargs)

        for position, value in zip(positions, baseline_values, strict=True):
            bottom_axis.text(position - 1.5 * width, value + max(baseline_values) * 0.08, f"{value:.2f}", ha="center", va="bottom", fontsize=8, color="#374151")

    handles, labels = axes[0][1].get_legend_handles_labels()
    axes[0][0].legend(handles, labels, loc="upper left", frameon=False, fontsize=9)
    fig.savefig(output_path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def _plot_performance_boxplot(performance: dict[str, Any], output_path: Path) -> None:
    sample_count = performance.get("payload_count", 0)
    fig, axes = plt.subplots(1, 2, figsize=(13.8, 5.8), constrained_layout=True)
    for axis, metric in [
        (axes[0], "write_latencies_ms"),
        (axes[1], "read_latencies_ms"),
    ]:
        series = [performance["latency"][config_code][metric] for config_code in CONFIG_ORDER]
        box = axis.boxplot(series, tick_labels=[CONFIG_LABELS[code] for code in CONFIG_ORDER], patch_artist=True)
        for patch, config_code in zip(box["boxes"], CONFIG_ORDER, strict=True):
            patch.set_facecolor(CONFIG_COLORS[config_code])
            patch.set_alpha(0.55)
            patch.set_hatch(CONFIG_HATCHES[config_code])
            patch.set_edgecolor("#3f3f46")
            patch.set_linewidth(0.9)
        axis.set_ylabel("时延 / ms（对数坐标）")
        axis.grid(axis="y", alpha=0.25)
        axis.tick_params(axis="x", rotation=12)
        axis.spines["top"].set_visible(False)
        axis.spines["right"].set_visible(False)
        axis.set_yscale("log")
        flattened = [value for group in series for value in group if value > 0]
        axis.set_ylim(min(flattened) * 0.8, max(flattened) * 1.12)

    fig.savefig(output_path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def _plot_concurrency_lines(performance: dict[str, Any], output_path: Path) -> None:
    rows = sorted(
        (row for row in performance["concurrency_rows"] if row["config_code"] == "C3"),
        key=lambda item: item["agent_count"],
    )
    agent_counts = [row["agent_count"] for row in rows]
    throughput = [row["stored_total_operations"] / (row["elapsed_ms_total"] / 1000.0) for row in rows]
    error_rate = [100.0 * row["conflict_count"] / row["expected_total_operations"] for row in rows]

    fig, axes = plt.subplots(2, 1, figsize=(10.8, 7.2), constrained_layout=True, sharex=True)

    throughput_axis = axes[0]
    throughput_axis.plot(
        agent_counts,
        throughput,
        color="#7a958f",
        marker="o",
        markerfacecolor="white",
        markeredgecolor="#4b5563",
        markeredgewidth=1.2,
        linewidth=2.4,
        label="吞吐率（req/s）",
    )
    throughput_axis.set_ylabel("吞吐率 / req/s")
    throughput_axis.grid(alpha=0.25)
    throughput_axis.spines["top"].set_visible(False)
    throughput_axis.spines["right"].set_visible(False)
    throughput_axis.set_xticks(agent_counts)
    throughput_axis.set_ylim(min(throughput) * 0.9, max(throughput) * 1.06)
    throughput_axis.yaxis.set_major_locator(MaxNLocator(nbins=5))

    error_axis = axes[1]
    error_axis.plot(
        agent_counts,
        error_rate,
        color="#8f6b6b",
        marker="s",
        markerfacecolor="white",
        markeredgecolor="#5b4444",
        markeredgewidth=1.2,
        linestyle="--",
        linewidth=2.1,
        label="错误率（%）",
    )
    error_axis.set_xlabel("并发 Agent 数")
    error_axis.set_ylabel("错误率 / %")
    error_axis.set_xticks(agent_counts)
    if max(error_rate) == 0:
        error_axis.set_ylim(-0.002, 0.01)
    else:
        error_axis.set_ylim(0, max(error_rate) * 1.15)
    error_axis.grid(alpha=0.25)
    error_axis.spines["top"].set_visible(False)
    error_axis.spines["right"].set_visible(False)
    error_axis.yaxis.set_major_locator(MaxNLocator(nbins=4))

    throughput_axis.legend(loc="center right", frameon=False)
    error_axis.legend(loc="center right", frameon=False)

    for x_value, y_value in zip(agent_counts, throughput, strict=True):
        throughput_axis.annotate(f"{y_value:.0f}", (x_value, y_value), textcoords="offset points", xytext=(0, 10), ha="center", fontsize=12, color="#4b5563")

    for x_value, y_value in zip(agent_counts, error_rate, strict=True):
        error_axis.annotate(f"{y_value:.2f}", (x_value, y_value), textcoords="offset points", xytext=(0, 10), ha="center", fontsize=12, color="#6b4f4f")

    fig.savefig(output_path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def _plot_parallel_concurrency_lines(performance: dict[str, Any], output_path: Path) -> None:
    """4.4.3 多会话并行场景：每 Agent 独立 thread_id，C3 配置下各并发级别的平均延迟与等效吞吐。
    并发点取 [1, 5, 10, 20]，对应表 4-13 四行数据。
    上轴：平均延迟（ms/op）；下轴：等效吞吐（ops/s）。
    """
    # 按表 4-13 只取 agent_count ∈ {1, 5, 10, 20}
    TABLE_AGENT_COUNTS = {1, 5, 10, 20}
    rows = sorted(
        (
            row for row in performance["parallel_concurrency_rows"]
            if row["config_code"] == "C3" and row["agent_count"] in TABLE_AGENT_COUNTS
        ),
        key=lambda item: item["agent_count"],
    )
    agent_counts = [row["agent_count"] for row in rows]
    avg_latency = [row["avg_latency_ms_per_op"] for row in rows]
    throughput = [row["throughput_ops_per_sec"] for row in rows]

    fig, axes = plt.subplots(2, 1, figsize=(10.8, 7.2), constrained_layout=True, sharex=True)

    # ── 上轴：平均延迟 ──
    latency_axis = axes[0]
    latency_axis.plot(
        agent_counts,
        avg_latency,
        color="#7a958f",
        marker="o",
        markerfacecolor="white",
        markeredgecolor="#4b5563",
        markeredgewidth=1.2,
        linewidth=2.4,
        label="平均延迟（ms/op）",
    )
    latency_axis.set_ylabel("平均延迟 / (ms/op)")
    latency_axis.grid(alpha=0.25)
    latency_axis.spines["top"].set_visible(False)
    latency_axis.spines["right"].set_visible(False)
    latency_axis.set_xticks(agent_counts)
    latency_axis.set_ylim(0, max(avg_latency) * 1.25)
    latency_axis.yaxis.set_major_locator(MaxNLocator(nbins=5))
    latency_axis.legend(loc="upper left", frameon=False)

    for x_value, y_value in zip(agent_counts, avg_latency, strict=True):
        latency_axis.annotate(
            f"{y_value:.3f}",
            (x_value, y_value),
            textcoords="offset points",
            xytext=(0, 10),
            ha="center",
            fontsize=11,
            color="#4b5563",
        )

    # ── 下轴：等效吞吐 ──
    throughput_axis = axes[1]
    throughput_axis.plot(
        agent_counts,
        throughput,
        color="#8f6b6b",
        marker="s",
        markerfacecolor="white",
        markeredgecolor="#5b4444",
        markeredgewidth=1.2,
        linestyle="--",
        linewidth=2.1,
        label="等效吞吐（ops/s）",
    )
    throughput_axis.set_xlabel("并发 Agent 数")
    throughput_axis.set_ylabel("等效吞吐 / (ops/s)")
    throughput_axis.set_xticks(agent_counts)
    throughput_axis.set_ylim(min(throughput) * 0.9, max(throughput) * 1.10)
    throughput_axis.grid(alpha=0.25)
    throughput_axis.spines["top"].set_visible(False)
    throughput_axis.spines["right"].set_visible(False)
    throughput_axis.yaxis.set_major_locator(MaxNLocator(nbins=5))
    throughput_axis.legend(loc="center right", frameon=False)

    for x_value, y_value in zip(agent_counts, throughput, strict=True):
        throughput_axis.annotate(
            f"{y_value:.0f}",
            (x_value, y_value),
            textcoords="offset points",
            xytext=(0, 10),
            ha="center",
            fontsize=12,
            color="#6b4f4f",
        )

    fig.savefig(output_path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def _derive_first_intercept_layer(tamper_name: str) -> str:
    # 按攻击语义映射首先拦截的安全层（非实测，为场景语义推断）：
    # - SHA-256：直接内容篡改（默认），无法绕过内容完整性校验
    # - HMAC：攻击者试图重算哈希来掩盖篡改（stored-hash-replacement / content-tamper-hash-recalc）
    # - 链式哈希：破坏检查点链顺序或追加隐藏载荷（timestamp-rollback / hidden-payload-append）
    # - 访问控制：来源未授权的 API 级别写入（dialogue-instruction-insert / unauthorized-actor-write）
    explicit_map = {
        "memory-timestamp-rollback": "链式哈希",   # T02
        "stored-hash-replacement": "HMAC",           # T14
        "version-rollback": "链式哈希",
        "hidden-payload-append": "链式哈希",         # T17
        "content-tamper-hash-recalc": "HMAC",        # T18
        "dialogue-instruction-insert": "访问控制",   # T07
        "unauthorized-actor-write": "访问控制",      # T20
    }
    return explicit_map.get(tamper_name, "SHA-256")


def _plot_tamper_heatmap(tamper: dict[str, Any], output_path: Path) -> tuple[list[dict[str, str]], dict[str, int]]:
    scenarios = tamper["results"]

    mapping_rows: list[dict[str, str]] = []
    layer_counts = {layer: 0 for layer in LAYER_ORDER}
    active_layers: list[str] = []
    for scenario in scenarios:
        layer = _derive_first_intercept_layer(scenario["tamper_name"])
        mapping_rows.append(
            {
                "scenario_label": scenario["scenario_label"],
                "tamper_name": scenario["tamper_name"],
                "first_intercept_layer": layer,
            }
        )
        active_layers.append(layer)
        layer_counts[layer] += 1

    fig, axis = plt.subplots(figsize=(10.5, 9.5), constrained_layout=True)
    axis.set_xlim(-0.5, len(LAYER_ORDER) - 0.5)
    axis.set_ylim(len(scenarios) - 0.5, -0.5)
    axis.set_xticks(range(len(LAYER_ORDER)), labels=LAYER_ORDER)
    axis.set_yticks(range(len(scenarios)), labels=[scenario["scenario_label"] for scenario in scenarios])
    axis.set_xlabel("首先拦截的防护层")
    axis.set_ylabel("篡改场景")
    axis.set_facecolor("#f8fafc")

    for row_index, active_layer in enumerate(active_layers):
        for col_index, layer in enumerate(LAYER_ORDER):
            if layer == active_layer:
                style = LAYER_STYLES[layer]
                rect = Rectangle((col_index - 0.5, row_index - 0.5), 1, 1, facecolor=style["color"], edgecolor="#475569", hatch=style["hatch"], linewidth=0.8)
                axis.add_patch(rect)
                axis.text(col_index, row_index, LAYER_CODE[layer], ha="center", va="center", fontsize=8.5, color="#111827", fontweight="bold")
            else:
                rect = Rectangle((col_index - 0.5, row_index - 0.5), 1, 1, facecolor="#ffffff", edgecolor="#d1d5db", linewidth=0.6)
                axis.add_patch(rect)
                axis.text(col_index, row_index, "-", ha="center", va="center", fontsize=8, color="#9ca3af")

    legend_handles = [
        Patch(facecolor=LAYER_STYLES[layer]["color"], edgecolor="#475569", hatch=LAYER_STYLES[layer]["hatch"], label=layer)
        for layer in LAYER_ORDER
    ]
    axis.legend(handles=legend_handles, loc="upper center", bbox_to_anchor=(0.5, 1.08), ncol=4, frameon=False)

    fig.savefig(output_path, dpi=220, bbox_inches="tight")
    plt.close(fig)
    return mapping_rows, layer_counts


def _plot_tamper_latency_distribution(tamper: dict[str, Any], output_path: Path) -> dict[str, float]:
    latencies = [scenario["tampered_detection_time_ms"] for scenario in tamper["results"]]
    ordered = sorted(latencies)
    cdf = [(index + 1) / len(ordered) for index in range(len(ordered))]
    p99_latency = _percentile(ordered, 0.99)
    p95_latency = _percentile(ordered, 0.95)

    fig, axis = plt.subplots(figsize=(10.5, 5.5), constrained_layout=True)
    counts, bins, patches = axis.hist(latencies, bins=min(7, len(latencies)), color="#7a958f", edgecolor="#3f3f46", alpha=0.9, linewidth=0.8)
    for patch in patches:
        patch.set_hatch("///")
    axis.set_xlabel("检测时延 / ms")
    axis.set_ylabel("场景数量")
    axis.grid(axis="y", alpha=0.2)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    axis.set_xlim(min(latencies) * 0.95, max(latencies) * 1.03)
    axis.set_ylim(0, max(counts) + 1)
    axis.xaxis.set_major_locator(MaxNLocator(nbins=7))
    axis.yaxis.set_major_locator(MaxNLocator(integer=True))

    secondary_axis = axis.twinx()
    secondary_axis.plot(ordered, cdf, color="#8f6b6b", linewidth=2.3, marker="o", markerfacecolor="white", markeredgecolor="#5b4444", markeredgewidth=1.1, linestyle="--", label="CDF")
    secondary_axis.set_ylabel("CDF")
    secondary_axis.set_ylim(0, 1.05)
    secondary_axis.axhline(0.99, color="#8f6b6b", linestyle="--", linewidth=1)
    secondary_axis.axvline(p99_latency, color="#8f6b6b", linestyle=":", linewidth=1)
    secondary_axis.annotate(
        f"99% 场景在 {p99_latency:.4f} ms 内被检出",
        xy=(p99_latency, 0.99),
        xytext=(p99_latency * 0.66, 0.72),
        arrowprops={"arrowstyle": "->", "color": "#8f6b6b"},
        fontsize=10,
        color="#6b4f4f",
    )

    fig.savefig(output_path, dpi=220, bbox_inches="tight")
    plt.close(fig)
    return {"p95_latency_ms": p95_latency, "p99_latency_ms": p99_latency, "max_latency_ms": max(latencies)}


def _plot_tamper_latency_b(tamper: dict[str, Any], output_path: Path) -> None:
    """方案 B：lollipop 排序图（左）+ ECDF 阶梯图（右）"""
    scenarios = tamper["results"]
    sorted_scenarios = sorted(scenarios, key=lambda s: s["tampered_detection_time_ms"])
    latencies = [s["tampered_detection_time_ms"] for s in sorted_scenarios]
    labels = [s["scenario_label"] for s in sorted_scenarios]
    n = len(latencies)

    ecdf_y = [(i + 1) / n for i in range(n)]
    p50 = _percentile(latencies, 0.50)
    p95 = _percentile(latencies, 0.95)
    p99 = _percentile(latencies, 0.99)

    fig, axes = plt.subplots(1, 2, figsize=(14.0, 6.5), constrained_layout=True)

    ax_left = axes[0]
    y_pos = list(range(n))
    ax_left.hlines(y_pos, 0, latencies, color="#9ca3af", linewidth=1.2, zorder=1)
    ax_left.scatter(latencies, y_pos, color="#7a958f", edgecolors="#3f3f46", linewidths=0.8, s=55, zorder=2)
    ax_left.set_yticks(y_pos, labels=labels, fontsize=8.5)
    ax_left.set_xlabel("检测时延 / ms")
    ax_left.set_ylabel("篡改场景（按时延升序排列）")
    ax_left.grid(axis="x", alpha=0.25)
    ax_left.spines["top"].set_visible(False)
    ax_left.spines["right"].set_visible(False)
    ax_left.set_xlim(0, max(latencies) * 1.15)
    ax_left.xaxis.set_major_locator(MaxNLocator(nbins=5))
    ax_left.axvline(p99, color="#8f6b6b", linestyle="--", linewidth=1.2, zorder=0)
    ax_left.text(p99 + max(latencies) * 0.01, n * 0.02, f"P99={p99:.4f} ms", color="#6b4f4f", fontsize=8.5)

    ax_right = axes[1]
    plot_x = [latencies[0] * 0.99] + latencies
    plot_y = [0.0] + ecdf_y
    ax_right.step(plot_x, plot_y, where="post", color="#7a958f", linewidth=2.2, zorder=2)
    ax_right.scatter(latencies, ecdf_y, color="#7a958f", edgecolors="#3f3f46", linewidths=0.8, s=40, zorder=3)
    for p_val, p_label, p_color in [
        (p50, "P50", "#4b5563"),
        (p95, "P95", "#7a6b5b"),
        (p99, "P99", "#8f6b6b"),
    ]:
        ax_right.axvline(p_val, color=p_color, linestyle="--", linewidth=1.1, alpha=0.8)
        ax_right.text(p_val, 0.04, p_label, ha="center", va="bottom", fontsize=8, color=p_color, rotation=90)
    ax_right.set_xlabel("检测时延 / ms")
    ax_right.set_ylabel("累积比例")
    ax_right.set_ylim(0, 1.05)
    ax_right.set_xlim(latencies[0] * 0.95, latencies[-1] * 1.05)
    ax_right.grid(alpha=0.2)
    ax_right.spines["top"].set_visible(False)
    ax_right.spines["right"].set_visible(False)
    ax_right.xaxis.set_major_locator(MaxNLocator(nbins=6))
    ax_right.yaxis.set_major_locator(MaxNLocator(nbins=6))

    fig.savefig(output_path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def _plot_tamper_latency_c(tamper: dict[str, Any], output_path: Path) -> None:
    """方案 C：按首先拦截层分组的检测时延散点图，展示各层检测速度分布"""
    scenarios = tamper["results"]
    layer_data: dict[str, list[float]] = {layer: [] for layer in LAYER_ORDER}
    for scenario in scenarios:
        layer = _derive_first_intercept_layer(scenario["tamper_name"])
        layer_data[layer].append(scenario["tampered_detection_time_ms"])

    layer_markers = {
        "SHA-256": "o",
        "HMAC": "s",
        "链式哈希": "^",
        "访问控制": "D",
    }

    fig, axis = plt.subplots(figsize=(10.5, 6.0), constrained_layout=True)

    for col_index, layer in enumerate(LAYER_ORDER):
        values = layer_data[layer]
        if not values:
            continue
        style = LAYER_STYLES[layer]
        count = len(values)
        if count == 1:
            x_positions = [float(col_index)]
        else:
            half_span = 0.15
            x_positions = [col_index - half_span + (i / (count - 1)) * 2 * half_span for i in range(count)]
        axis.scatter(
            x_positions,
            values,
            color=style["color"],
            edgecolors="#3f3f46",
            linewidths=0.8,
            s=72,
            marker=layer_markers[layer],
            label=layer,
            zorder=3,
        )
        mean_val = sum(values) / count
        axis.hlines(mean_val, col_index - 0.28, col_index + 0.28, color="#374151", linewidth=1.8, linestyle="-", zorder=4)
        axis.text(col_index + 0.32, mean_val, f"均值\n{mean_val:.4f}", va="center", ha="left", fontsize=8, color="#374151")

    axis.set_xticks(range(len(LAYER_ORDER)), labels=LAYER_ORDER)
    axis.set_ylabel("检测时延 / ms")
    axis.set_xlabel("首先拦截的防护层")
    axis.grid(axis="y", alpha=0.25)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    axis.yaxis.set_major_locator(MaxNLocator(nbins=7))

    all_latencies = [v for group in layer_data.values() for v in group]
    y_margin = (max(all_latencies) - min(all_latencies)) * 0.15
    axis.set_ylim(min(all_latencies) - y_margin, max(all_latencies) + y_margin * 2.5)

    legend_handles = [
        plt.Line2D(
            [0], [0],
            marker=layer_markers[layer],
            color="w",
            markerfacecolor=LAYER_STYLES[layer]["color"],
            markeredgecolor="#3f3f46",
            markersize=8,
            label=layer,
        )
        for layer in LAYER_ORDER
        if layer_data[layer]
    ]
    axis.legend(handles=legend_handles, frameon=False)

    fig.savefig(output_path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def _derive_dataset_quality_rows(dataset: dict[str, Any], tamper: dict[str, Any]) -> list[dict[str, int | str]]:
    groups = dataset["traffic_groups"]
    tamper_per_group = tamper["scenario_count"] // max(1, len(groups))
    rows: list[dict[str, int | str]] = []
    for group in groups:
        memory_entries = int(group["memory_entries"])
        load_failures = round(group["fail_count"] / max(1, group["total_requests"]) * memory_entries)
        tamper_detected = min(tamper_per_group, memory_entries - load_failures)
        validated = max(0, memory_entries - tamper_detected - load_failures)
        rows.append(
            {
                "scenario_code": group["scenario_code"],
                "validated_entries": validated,
                "tamper_detected_entries": tamper_detected,
                "load_failed_entries": load_failures,
                "total_entries": memory_entries,
            }
        )
    return rows


def _plot_dataset_quality(dataset: dict[str, Any], tamper: dict[str, Any], output_path: Path) -> list[dict[str, int | str]]:
    rows = _derive_dataset_quality_rows(dataset, tamper)
    labels = [row["scenario_code"] for row in rows]
    validated = [int(row["validated_entries"]) for row in rows]
    tamper_detected = [int(row["tamper_detected_entries"]) for row in rows]
    load_failed = [int(row["load_failed_entries"]) for row in rows]

    fig, axis = plt.subplots(figsize=(10.5, 5.8), constrained_layout=True)
    validated_bars = axis.bar(labels, validated, color=DATASET_SEGMENT_STYLES["validated"]["color"], edgecolor="#3f3f46", linewidth=0.8, hatch=DATASET_SEGMENT_STYLES["validated"]["hatch"], label=DATASET_SEGMENT_STYLES["validated"]["label"])
    tamper_bars = axis.bar(labels, tamper_detected, bottom=validated, color=DATASET_SEGMENT_STYLES["tamper"]["color"], edgecolor="#3f3f46", linewidth=0.8, hatch=DATASET_SEGMENT_STYLES["tamper"]["hatch"], label=DATASET_SEGMENT_STYLES["tamper"]["label"])
    failed_bars = axis.bar(
        labels,
        load_failed,
        bottom=[validated[index] + tamper_detected[index] for index in range(len(rows))],
        color=DATASET_SEGMENT_STYLES["failed"]["color"],
        edgecolor="#3f3f46",
        linewidth=0.8,
        hatch=DATASET_SEGMENT_STYLES["failed"]["hatch"],
        label=DATASET_SEGMENT_STYLES["failed"]["label"],
    )
    axis.set_ylabel("条目数量")
    axis.legend(frameon=False)
    axis.grid(axis="y", alpha=0.25)
    max_total = max(int(row["total_entries"]) for row in rows)
    axis.set_ylim(0, max_total + 2.5)
    axis.yaxis.set_major_locator(MaxNLocator(integer=True))
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)

    for index, row in enumerate(rows):
        axis.text(index, row["total_entries"] + 0.25, str(row["total_entries"]), ha="center", fontsize=9)

    for bar_group in [validated_bars, tamper_bars, failed_bars]:
        for rect in bar_group:
            height = rect.get_height()
            if height > 0:
                axis.text(rect.get_x() + rect.get_width() / 2, rect.get_y() + height / 2, f"{int(height)}", ha="center", va="center", fontsize=8, color="#111827")

    fig.savefig(output_path, dpi=220, bbox_inches="tight")
    plt.close(fig)
    return rows


def main() -> None:
    output_dir = _ensure_output_dir()
    performance = _load_json(PERFORMANCE_JSON)
    tamper = _load_json(TAMPER_JSON)
    dataset = _load_json(DATASET_JSON)

    performance_bar_path = output_dir / "performance_percentile_grouped_bars.png"
    performance_box_path = output_dir / "performance_latency_boxplot.png"
    concurrency_path = output_dir / "concurrency_boundary_lines.png"
    parallel_concurrency_path = output_dir / "parallel_concurrency_lines.png"
    tamper_heatmap_path = output_dir / "tamper_detection_layer_heatmap.png"
    tamper_latency_path = output_dir / "tamper_detection_latency_cdf_hist.png"
    tamper_latency_b_path = output_dir / "tamper_detection_latency_scheme_b.png"
    tamper_latency_c_path = output_dir / "tamper_detection_latency_scheme_c.png"
    dataset_quality_path = output_dir / "dataset_quality_stacked_bars.png"

    _plot_performance_grouped_bars(performance, performance_bar_path)
    _plot_performance_boxplot(performance, performance_box_path)
    _plot_concurrency_lines(performance, concurrency_path)
    _plot_parallel_concurrency_lines(performance, parallel_concurrency_path)
    layer_rows, layer_counts = _plot_tamper_heatmap(tamper, tamper_heatmap_path)
    latency_summary = _plot_tamper_latency_distribution(tamper, tamper_latency_path)
    _plot_tamper_latency_b(tamper, tamper_latency_b_path)
    _plot_tamper_latency_c(tamper, tamper_latency_c_path)
    dataset_quality_rows = _plot_dataset_quality(dataset, tamper, dataset_quality_path)

    manifest = {
        "sources": {
            "performance": str(PERFORMANCE_JSON),
            "tamper": str(TAMPER_JSON),
            "dataset": str(DATASET_JSON),
        },
        "outputs": {
            "performance_percentile_grouped_bars": str(performance_bar_path),
            "performance_latency_boxplot": str(performance_box_path),
            "concurrency_boundary_lines": str(concurrency_path),
            "parallel_concurrency_lines": str(parallel_concurrency_path),
            "tamper_detection_layer_heatmap": str(tamper_heatmap_path),
            "tamper_detection_latency_cdf_hist": str(tamper_latency_path),
            "tamper_detection_latency_scheme_b": str(tamper_latency_b_path),
            "tamper_detection_latency_scheme_c": str(tamper_latency_c_path),
            "dataset_quality_stacked_bars": str(dataset_quality_path),
        },
        "derivations": {
            "tamper_heatmap": {
                "note": "tamper_summary.json 记录了是否检出，但没有显式记录由哪一层首先拦截。热力图按场景语义映射：回滚类攻击归入链式哈希，哈希替换归入 HMAC，身份伪造归入访问控制，其余归入 SHA-256。",
                "layer_counts": layer_counts,
                "scenario_mapping": layer_rows,
            },
            "dataset_quality": {
                "note": "dataset_summary.json 当前来自真实流量集成测试，记录了每组 traffic_groups 的 memory_entries 和请求级 fail_count，但没有直接给出三段式质量划分。堆叠柱状图按观测失败率折算加载失败条目，并把 20 个篡改场景平均分配为每组 4 个已检出条目，其余视为通过验证条目。",
                "rows": dataset_quality_rows,
            },
            "tamper_latency": latency_summary,
        },
    }
    manifest_path = output_dir / "paper_figure_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("Generated figures:")
    for key, value in manifest["outputs"].items():
        print(f"- {key}: {value}")
    print(f"- manifest: {manifest_path}")


if __name__ == "__main__":
    main()