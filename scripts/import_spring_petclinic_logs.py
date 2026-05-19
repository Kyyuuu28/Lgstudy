"""
Spring Petclinic 日志转换脚本

将 Spring Petclinic Microservices 产生的原始日志文件转换为当前项目的
标准 JSON 数据集格式，供系统测试、数据导入和离线分析使用。

默认行为：
  - 递归扫描输入目录下的 .log 文件
  - 按父目录分组，将同一目录下的多个服务日志合并为一个会话
  - 将 Spring Boot 常见日志格式归一化为当前解析器支持的标准文本格式
  - 产出 sessions / logs / diagnoses / repairs 四类 JSON 文件

示例：
    python scripts/import_spring_petclinic_logs.py --input C:/petclinic/target
    python scripts/import_spring_petclinic_logs.py --input C:/petclinic/logs --group-by file
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

# 确保项目根目录在 sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


SPRING_BOOT_PATTERN = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:[\.,]\d{3,6})?(?:Z|[+-]\d{2}:?\d{2})?)"
    r"\s+(?P<level>TRACE|DEBUG|INFO|WARN|ERROR|FATAL)\s+"
    r"(?:(?P<pid>\d+)\s+)?---\s+\[(?P<thread>[^\]]+)\]\s+"
    r"(?P<logger>[^:]+)\s+:\s+(?P<message>.+)$"
)

STANDARD_PATTERN = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s+"
    r"(?P<level>DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL)\s+"
    r"(?:\[(?P<source>[^\]]+)\]\s+)?(?P<message>.+)$"
)

SIMPLIFIED_PATTERN = re.compile(
    r"^\[(?P<level>DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL)\]\s+"
    r"(?:(?P<source>\S+):\s+)?(?P<message>.+)$"
)


@dataclass
class LogChunk:
    timestamp: str
    level: str
    source: str
    message: str
    metadata: Dict[str, Any]


def _normalize_level(level: str) -> str:
    mapped = {
        "TRACE": "DEBUG",
        "WARN": "WARNING",
        "FATAL": "CRITICAL",
    }
    return mapped.get(level.upper(), level.upper())


def _normalize_timestamp(value: str) -> str:
    return value.replace(",", ".")


def _coerce_source(path: Path) -> str:
    stem = path.stem.lower()
    service = re.sub(r"[^a-z0-9]+", "-", stem).strip("-")
    return service or "petclinic"


def _read_text(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def _flush_chunk(chunks: List[LogChunk], current: LogChunk | None) -> None:
    if current is None:
        return
    current.message = re.sub(r"\s+", " ", current.message).strip()
    if current.message:
        chunks.append(current)


def _parse_line(line: str, default_source: str, source_file: str) -> LogChunk | None:
    spring = SPRING_BOOT_PATTERN.match(line)
    if spring:
        groups = spring.groupdict()
        metadata = {
            "service": default_source,
            "source_file": source_file,
            "logger": groups["logger"].strip(),
            "thread": groups["thread"].strip(),
        }
        if groups.get("pid"):
            metadata["pid"] = groups["pid"]
        return LogChunk(
            timestamp=_normalize_timestamp(groups["timestamp"]),
            level=_normalize_level(groups["level"]),
            source=default_source,
            message=groups["message"].strip(),
            metadata=metadata,
        )

    standard = STANDARD_PATTERN.match(line)
    if standard:
        groups = standard.groupdict()
        source = groups.get("source") or default_source
        return LogChunk(
            timestamp=_normalize_timestamp(groups["timestamp"]),
            level=_normalize_level(groups["level"]),
            source=source,
            message=groups["message"].strip(),
            metadata={
                "service": default_source,
                "source_file": source_file,
                "parsed_source": source,
            },
        )

    simplified = SIMPLIFIED_PATTERN.match(line)
    if simplified:
        groups = simplified.groupdict()
        source = groups.get("source") or default_source
        return LogChunk(
            timestamp=datetime.now().isoformat(timespec="seconds"),
            level=_normalize_level(groups["level"]),
            source=source,
            message=groups["message"].strip(),
            metadata={
                "service": default_source,
                "source_file": source_file,
                "parsed_source": source,
            },
        )

    return None


def _normalize_log_file(path: Path, input_dir: Path) -> List[LogChunk]:
    default_source = _coerce_source(path)
    source_file = str(path.relative_to(input_dir)).replace("\\", "/")
    content = _read_text(path)
    chunks: List[LogChunk] = []
    current: LogChunk | None = None

    for raw_line in content.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue

        parsed = _parse_line(line.strip(), default_source, source_file)
        if parsed:
            _flush_chunk(chunks, current)
            current = parsed
            continue

        if current is None:
            current = LogChunk(
                timestamp=datetime.now().isoformat(timespec="seconds"),
                level="INFO",
                source=default_source,
                message=line.strip(),
                metadata={
                    "service": default_source,
                    "source_file": source_file,
                },
            )
            continue

        current.message = f"{current.message} | {line.strip()}"

    _flush_chunk(chunks, current)
    return chunks


def _chunk_to_line(chunk: LogChunk) -> str:
    return f"{chunk.timestamp} {chunk.level} [{chunk.source}] {chunk.message}"


def _run_offline_diagnosis(raw_logs: str) -> Dict[str, dict]:
    from src.app.agents.log_collector import _build_summary, _parse_raw_logs
    from src.app.agents.diagnosis import _assess_health, _match_faults
    from src.app.agents.repair import _generate_suggestions
    from src.app.models import DiagnosisResult

    entries = _parse_raw_logs(raw_logs)
    summary = _build_summary(entries)
    log_summary = summary.model_dump()

    faults = _match_faults(log_summary)
    overall_health, risk_level = _assess_health(faults, log_summary)

    if faults:
        summary_parts = [f"发现 {len(faults)} 个故障:"]
        for index, fault in enumerate(faults, 1):
            summary_parts.append(
                f"  {index}. [{fault.severity.upper()}] {fault.fault_type} - {fault.affected_component}"
            )
        diagnosis_summary = "\n".join(summary_parts)
    else:
        diagnosis_summary = "未发现明显故障，系统运行正常。"

    diagnosis = DiagnosisResult(
        faults=faults,
        overall_health=overall_health,
        risk_level=risk_level,
        summary=diagnosis_summary,
    )
    diagnosis_result = diagnosis.model_dump()
    repair_suggestion = _generate_suggestions(diagnosis_result).model_dump()

    return {
        "log_summary": log_summary,
        "diagnosis_result": diagnosis_result,
        "repair_suggestion": repair_suggestion,
    }


def _attach_chunk_metadata(log_summary: Dict[str, Any], chunks: List[LogChunk]) -> Dict[str, Any]:
    parsed_logs = log_summary.get("parsed_logs", [])
    for parsed_log, chunk in zip(parsed_logs, chunks):
        existing = parsed_log.get("metadata") or {}
        parsed_log["metadata"] = {**existing, **chunk.metadata}
    return log_summary


def _write_json(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def _group_log_files(input_dir: Path, files: List[Path], group_by: str) -> List[Tuple[str, List[Path]]]:
    grouped: Dict[str, List[Path]] = {}
    for path in files:
        if group_by == "file":
            key = path.stem
        else:
            relative_parent = path.parent.relative_to(input_dir) if path.parent != input_dir else Path("root")
            key = str(relative_parent).replace("\\", "-").replace("/", "-")
        grouped.setdefault(key or "root", []).append(path)

    return [(key, sorted(paths)) for key, paths in sorted(grouped.items())]


def _discover_log_files(input_dir: Path, patterns: Iterable[str]) -> List[Path]:
    found: List[Path] = []
    for pattern in patterns:
        found.extend(input_dir.rglob(pattern))
    return sorted({path for path in found if path.is_file() and path.stat().st_size > 0})


def _build_scenario_name(group_key: str, paths: List[Path]) -> str:
    if len(paths) == 1:
        return f"Spring Petclinic - {paths[0].stem}"
    suffix = group_key if group_key != "root" else "multi-service"
    return f"Spring Petclinic - {suffix}"


def convert_petclinic_logs(input_dir: Path, output_dir: Path, group_by: str, session_prefix: str) -> int:
    files = _discover_log_files(input_dir, ["*.log"])
    if not files:
        raise FileNotFoundError(f"未在 {input_dir} 下找到可转换的 .log 文件")

    dirs = {
        "sessions": output_dir / "sessions",
        "logs": output_dir / "logs",
        "diagnoses": output_dir / "diagnoses",
        "repairs": output_dir / "repairs",
    }
    for directory in dirs.values():
        directory.mkdir(parents=True, exist_ok=True)

    groups = _group_log_files(input_dir, files, group_by)
    generated = 0

    for index, (group_key, group_files) in enumerate(groups, 1):
        session_id = f"{session_prefix}-{index:03d}"
        chunks: List[LogChunk] = []
        source_files: List[str] = []
        for path in group_files:
            normalized = _normalize_log_file(path, input_dir)
            chunks.extend(normalized)
            source_files.append(str(path.relative_to(input_dir)).replace("\\", "/"))

        normalized_lines = [_chunk_to_line(chunk) for chunk in chunks]
        raw_logs = "\n".join(normalized_lines)
        now = datetime.now().isoformat()
        results = _run_offline_diagnosis(raw_logs)
        results["log_summary"] = _attach_chunk_metadata(results["log_summary"], chunks)
        scenario_name = _build_scenario_name(group_key, group_files)

        session_data = {
            "session_id": session_id,
            "status": "completed",
            "created_at": now,
            "updated_at": now,
            "scenario": scenario_name,
            "log_summary": results["log_summary"],
            "diagnosis_result": results["diagnosis_result"],
            "repair_suggestion": results["repair_suggestion"],
        }
        _write_json(dirs["sessions"] / f"{session_id}.json", session_data)

        log_data = {
            "session_id": session_id,
            "raw_text": raw_logs,
            "summary": results["log_summary"],
            "collected_at": now,
            "source_files": source_files,
        }
        _write_json(dirs["logs"] / f"{session_id}.json", log_data)

        diagnosis_data = {
            "session_id": session_id,
            "diagnosis": results["diagnosis_result"],
            "diagnosed_at": now,
        }
        _write_json(dirs["diagnoses"] / f"{session_id}.json", diagnosis_data)

        repair_data = {
            "session_id": session_id,
            "suggestion": results["repair_suggestion"],
            "generated_at": now,
        }
        _write_json(dirs["repairs"] / f"{session_id}.json", repair_data)

        print(
            f"  [{index}/{len(groups)}] 生成 {session_id}，来源文件 {len(group_files)} 个，"
            f"标准化日志 {len(normalized_lines)} 条"
        )
        generated += 1

    return generated


def main() -> None:
    parser = argparse.ArgumentParser(description="将 Spring Petclinic 日志转换为标准 JSON 数据集")
    parser.add_argument("--input", required=True, help="Spring Petclinic 日志根目录")
    parser.add_argument(
        "--output",
        default=str(PROJECT_ROOT / "data" / "petclinic_dataset"),
        help="输出目录，默认 data/petclinic_dataset",
    )
    parser.add_argument(
        "--group-by",
        choices=["parent", "file"],
        default="parent",
        help="按父目录或按单文件生成会话，默认 parent",
    )
    parser.add_argument(
        "--session-prefix",
        default="petclinic",
        help="生成的 session_id 前缀，默认 petclinic",
    )
    args = parser.parse_args()

    input_dir = Path(args.input).expanduser().resolve()
    output_dir = Path(args.output).expanduser().resolve()

    if not input_dir.exists() or not input_dir.is_dir():
        raise NotADirectoryError(f"输入目录不存在或不是目录: {input_dir}")

    print(f"📥 开始转换 Spring Petclinic 日志: {input_dir}")
    print(f"📤 输出目录: {output_dir}")
    generated = convert_petclinic_logs(input_dir, output_dir, args.group_by, args.session_prefix)
    print(f"\n✅ 转换完成，共生成 {generated} 个会话数据集")


if __name__ == "__main__":
    main()