from __future__ import annotations

import gc
import os
import time
from contextlib import contextmanager
from typing import Iterator

import psutil
from fastapi import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest


PROCESS = psutil.Process(os.getpid())


HTTP_REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds.",
    labelnames=("path", "method", "status_code", "secure_mode"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)
HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total number of HTTP requests.",
    labelnames=("path", "method", "status_code", "secure_mode"),
)
WORKFLOW_DURATION = Histogram(
    "workflow_execution_duration_seconds",
    "Workflow execution latency in seconds.",
    labelnames=("workflow", "secure_mode", "status"),
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)
CHECKPOINT_OPERATION_DURATION = Histogram(
    "checkpoint_operation_duration_seconds",
    "Checkpoint read and write latency in seconds.",
    labelnames=("operation", "secure_mode", "backend", "status"),
    buckets=(0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0),
)
STORAGE_OPERATION_DURATION = Histogram(
    "storage_operation_duration_seconds",
    "Storage backend latency in seconds.",
    labelnames=("backend", "operation", "status"),
    buckets=(0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0),
)
STORAGE_BACKEND_AVAILABLE = Gauge(
    "storage_backend_available",
    "Whether a storage backend is available.",
    labelnames=("backend",),
)
TAMPER_DETECTION_CHECKS_TOTAL = Counter(
    "tamper_detection_checks_total",
    "Total number of tamper detection checks.",
    labelnames=("tamper_type", "secure_mode"),
)
TAMPER_DETECTED_TOTAL = Counter(
    "tamper_detected_total",
    "Total number of tamper events detected.",
    labelnames=("tamper_type", "secure_mode"),
)
TAMPER_DETECTION_DURATION = Histogram(
    "tamper_detection_duration_seconds",
    "Latency of tamper detection checks in seconds.",
    labelnames=("tamper_type", "secure_mode", "outcome"),
    buckets=(0.0001, 0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1),
)
HASH_OPERATION_DURATION = Histogram(
    "hash_operation_duration_seconds",
    "Latency of hash, HMAC and chain-hash operations in seconds.",
    labelnames=("phase", "secure_mode"),
    buckets=(0.00005, 0.0001, 0.00025, 0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025),
)

SYSTEM_CPU_USAGE_PERCENT = Gauge("system_cpu_usage_percent", "System CPU usage percent.")
SYSTEM_MEMORY_USAGE_PERCENT = Gauge("system_memory_usage_percent", "System memory usage percent.")
PROCESS_CPU_USAGE_PERCENT = Gauge("process_cpu_usage_percent", "Process CPU usage percent.")
PROCESS_RESIDENT_MEMORY_BYTES = Gauge("process_resident_memory_bytes", "Process resident memory usage in bytes.")
PYTHON_GC_OBJECTS = Gauge("python_gc_objects", "GC generation object counters.", labelnames=("generation",))


SYSTEM_CPU_USAGE_PERCENT.set_function(lambda: psutil.cpu_percent(interval=None))
SYSTEM_MEMORY_USAGE_PERCENT.set_function(lambda: float(psutil.virtual_memory().percent))
PROCESS_CPU_USAGE_PERCENT.set_function(lambda: PROCESS.cpu_percent(interval=None))
PROCESS_RESIDENT_MEMORY_BYTES.set_function(lambda: float(PROCESS.memory_info().rss))
for generation in range(3):
    PYTHON_GC_OBJECTS.labels(str(generation)).set_function(lambda generation=generation: float(gc.get_count()[generation]))


def normalize_secure_mode(value: object) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    text = str(value or "unknown").strip().lower()
    if text in {"true", "false", "compare", "unknown", "n/a"}:
        return text
    return "unknown"


def render_metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def record_http_request(path: str, method: str, status_code: int, secure_mode: object, duration_seconds: float) -> None:
    labels = {
        "path": path,
        "method": method,
        "status_code": str(status_code),
        "secure_mode": normalize_secure_mode(secure_mode),
    }
    HTTP_REQUEST_DURATION.labels(**labels).observe(duration_seconds)
    HTTP_REQUESTS_TOTAL.labels(**labels).inc()


@contextmanager
def observe_workflow(workflow: str, secure_mode: object) -> Iterator[None]:
    started_at = time.perf_counter()
    status = "success"
    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        WORKFLOW_DURATION.labels(workflow=workflow, secure_mode=normalize_secure_mode(secure_mode), status=status).observe(
            time.perf_counter() - started_at
        )


@contextmanager
def observe_checkpoint_operation(operation: str, secure_mode: object, backend: str = "langgraph") -> Iterator[None]:
    started_at = time.perf_counter()
    status = "success"
    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        CHECKPOINT_OPERATION_DURATION.labels(
            operation=operation,
            secure_mode=normalize_secure_mode(secure_mode),
            backend=backend,
            status=status,
        ).observe(time.perf_counter() - started_at)


@contextmanager
def observe_storage_operation(backend: str, operation: str) -> Iterator[None]:
    started_at = time.perf_counter()
    status = "success"
    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        STORAGE_OPERATION_DURATION.labels(backend=backend, operation=operation, status=status).observe(
            time.perf_counter() - started_at
        )


def mark_storage_backend(backend: str, available: bool) -> None:
    STORAGE_BACKEND_AVAILABLE.labels(backend=backend).set(1 if available else 0)


def observe_hash_operation(phase: str, secure_mode: object, duration_seconds: float) -> None:
    HASH_OPERATION_DURATION.labels(phase=phase, secure_mode=normalize_secure_mode(secure_mode)).observe(duration_seconds)


def record_tamper_detection(tamper_type: str, secure_mode: object, detected: bool, duration_seconds: float) -> None:
    secure_mode_label = normalize_secure_mode(secure_mode)
    TAMPER_DETECTION_CHECKS_TOTAL.labels(tamper_type=tamper_type, secure_mode=secure_mode_label).inc()
    if detected:
        TAMPER_DETECTED_TOTAL.labels(tamper_type=tamper_type, secure_mode=secure_mode_label).inc()
    TAMPER_DETECTION_DURATION.labels(
        tamper_type=tamper_type,
        secure_mode=secure_mode_label,
        outcome="detected" if detected else "clean",
    ).observe(duration_seconds)