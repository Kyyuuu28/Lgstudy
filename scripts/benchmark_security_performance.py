"""安全性能 benchmark 脚本。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.benchmarking.security_performance import (
    DEFAULT_BENCHMARK_ROOT,
    build_default_output_path,
    generate_security_performance_report,
    print_summary,
    write_report,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行安全性能 benchmark")
    parser.add_argument("--benchmark-root", default=str(DEFAULT_BENCHMARK_ROOT), help="benchmark 根目录")
    parser.add_argument("--sample-limit", type=int, default=200, help="用于延迟与哈希开销测试的 memory entry 数量")
    parser.add_argument("--agent-count", type=int, default=10, help="并发 Agent 数量")
    parser.add_argument("--ops-per-agent", type=int, default=20, help="每个 Agent 的并发操作次数")
    parser.add_argument("--memory-latency-threshold-ms", type=float, default=500.0, help="记忆读写延迟阈值")
    parser.add_argument("--tamper-threshold-ms", type=float, default=100.0, help="篡改检测响应阈值")
    parser.add_argument(
        "--output",
        default="",
        help="输出 JSON 报告路径；默认写入 benchmark_root/performance_reports/",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    benchmark_root = Path(args.benchmark_root).resolve()
    output_path = Path(args.output).resolve() if args.output else build_default_output_path(benchmark_root)
    report = generate_security_performance_report(
        benchmark_root=benchmark_root,
        sample_limit=args.sample_limit,
        agent_count=args.agent_count,
        ops_per_agent=args.ops_per_agent,
        memory_latency_threshold_ms=args.memory_latency_threshold_ms,
        tamper_threshold_ms=args.tamper_threshold_ms,
    )
    write_report(report, output_path)
    print_summary(report, output_path)
    return 0 if report["assessment"]["all_hard_requirements_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())