from __future__ import annotations

from pathlib import Path

import pytest

from src.benchmarking.security_performance import (
    DEFAULT_BENCHMARK_ROOT,
    benchmark_hash_overhead,
    benchmark_memory_latency,
    benchmark_single_tamper_scenario,
    benchmark_tamper_detection,
    load_multi_agent_payloads,
    load_tamper_scenarios,
)


BENCHMARK_ROOT = Path(DEFAULT_BENCHMARK_ROOT)
SAMPLE_LIMITS = [50, 100, 150, 200]
TAMPER_SCENARIOS = load_tamper_scenarios(BENCHMARK_ROOT)


def _benchmark_pedantic(benchmark, func, *args):
    return benchmark.pedantic(func, args=args, rounds=3, iterations=1, warmup_rounds=0)


@pytest.mark.parametrize("sample_limit", SAMPLE_LIMITS)
def test_memory_latency_benchmark(benchmark, sample_limit: int) -> None:
    payloads = load_multi_agent_payloads(BENCHMARK_ROOT, sample_limit=sample_limit)
    result = _benchmark_pedantic(benchmark, benchmark_memory_latency, payloads)
    benchmark.extra_info.update(
        {
            "chart": "latency",
            "sample_limit": sample_limit,
            "payload_count": len(payloads),
            "baseline": result["baseline"],
            "secure": result["secure"],
        }
    )

    secure = result["secure"]
    assert secure["write_latency_ms"]["p95_ms"] <= 500.0
    assert secure["read_latency_ms"]["p95_ms"] <= 500.0


def test_tamper_detection_benchmark(benchmark) -> None:
    scenarios = TAMPER_SCENARIOS
    result = _benchmark_pedantic(benchmark, benchmark_tamper_detection, scenarios)
    benchmark.extra_info.update(
        {
            "chart": "tamper-summary",
            "scenario_count": len(scenarios),
            "result": result,
        }
    )

    assert result["tampered_detection_ms"]["p95_ms"] <= 100.0
    assert result["accuracy"] == 1.0


@pytest.mark.parametrize(
    "scenario",
    TAMPER_SCENARIOS,
    ids=lambda scenario: f"{scenario['scenario_id']}-{scenario['tamper_name']}",
)
def test_tamper_detection_by_type_benchmark(benchmark, scenario: dict[str, object]) -> None:
    result = _benchmark_pedantic(benchmark, benchmark_single_tamper_scenario, scenario)
    benchmark.extra_info.update(
        {
            "chart": "tamper-types",
            "scenario_id": result["scenario_id"],
            "tamper_name": result["tamper_name"],
            "target_kind": result["target_kind"],
            "tamper_detected": result["tamper_detected"],
            "tampered_detection_time_ms": result["tampered_detection_time_ms"],
        }
    )

    assert result["original_valid"] is True
    assert result["tamper_detected"] is True


@pytest.mark.parametrize("sample_limit", SAMPLE_LIMITS)
def test_hash_overhead_benchmark(benchmark, sample_limit: int) -> None:
    payloads = load_multi_agent_payloads(BENCHMARK_ROOT, sample_limit=sample_limit)
    result = _benchmark_pedantic(benchmark, benchmark_hash_overhead, payloads)
    benchmark.extra_info.update(
        {
            "chart": "hash-overhead",
            "sample_limit": sample_limit,
            "raw_payload_bytes_total": result["raw_payload_bytes_total"],
            "wrapped_payload_bytes_total": result["wrapped_payload_bytes_total"],
            "baseline_serialization_cpu_ms_total": result["baseline_serialization_cpu_ms_total"],
            "wrap_cpu_ms_total": result["wrap_cpu_ms_total"],
            "verify_cpu_ms_total": result["verify_cpu_ms_total"],
            "hash_operation_ms_total": result["hash_operation_ms_total"],
            "repeat_factor": result["repeat_factor"],
            "storage_overhead_ratio": result["storage_overhead_ratio"],
        }
    )

    assert result["wrap_cpu_ms_total"] >= 0.0
    assert result["verify_cpu_ms_total"] >= 0.0
    assert result["storage_overhead_bytes_per_item"] > 0.0