"""
应用层 - FastAPI 后端服务

提供 REST API 供前端调用：
  - POST /api/diagnose     提交日志进行诊断
  - GET  /api/sessions     列出所有会话
  - GET  /api/session/{id} 获取会话详情
  - GET  /api/memory/{id}  查看 LangGraph Memory
  - DELETE /api/session/{id} 删除会话
  - GET  /                 前端页面
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, Field

from config import GRAFANA_BASE_URL, GRAFANA_OVERVIEW_DASHBOARD_PATH
from src.app import file_store
from src.app.agents.diagnosis import _assess_health, _match_faults
from src.app.agents.log_collector import _build_summary, _parse_raw_logs
from src.app.agents.repair import _generate_suggestions
from src.app.models import WorkflowSession, WorkflowStatus
from src.app.models import DiagnosisResult
from src.monitoring import record_http_request, record_tamper_detection, render_metrics
from src.app.workflow import (
    run_diagnosis, get_workflow_state, get_memory_saver,
    run_original_diagnosis, get_original_memory, list_agent_checkpoints,
)

logger = logging.getLogger(__name__)

COMPARE_SESSION_BASELINES: dict[str, str] = {}

TAMPERED_LOGS = """2024-03-10 08:15:23 INFO [app-server] Application started successfully on port 8080
2024-03-10 08:28:00 WARNING [disk-monitor] Disk usage at 99% on /data partition
2024-03-10 08:28:02 CRITICAL [disk-monitor] No space left on device while writing /data/app.log
"""

# ------------------------------------------------------------------ #
#  FastAPI 应用
# ------------------------------------------------------------------ #

app = FastAPI(
    title="智能日志运维系统",
    description="基于 LangGraph 的自动日志诊断与修复建议系统",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def disable_frontend_cache(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.middleware("http")
async def collect_prometheus_metrics(request: Request, call_next):
    started_at = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        route = request.scope.get("route")
        path_label = getattr(route, "path", request.url.path)
        secure_mode = getattr(request.state, "metrics_secure_mode", "unknown")
        record_http_request(
            path=path_label,
            method=request.method,
            status_code=status_code,
            secure_mode=secure_mode,
            duration_seconds=time.perf_counter() - started_at,
        )

# 静态文件
STATIC_DIR = Path(__file__).parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# ------------------------------------------------------------------ #
#  请求/响应模型
# ------------------------------------------------------------------ #


class DiagnoseRequest(BaseModel):
    """诊断请求"""
    raw_logs: str = Field(..., min_length=1, description="原始日志文本")
    session_id: Optional[str] = Field(None, description="会话ID，不提供则自动生成")
    secure_mode: bool = Field(True, description="是否启用防篡改安全模式")


class DiagnoseResponse(BaseModel):
    """诊断响应"""
    session_id: str
    status: str
    log_summary: Dict[str, Any]
    diagnosis_result: Dict[str, Any]
    repair_suggestion: Dict[str, Any]
    messages: list


class SessionListResponse(BaseModel):
    """会话列表响应"""
    sessions: list
    total: int


def _session_preview(session: Dict[str, Any]) -> Dict[str, Any]:
    """为列表页构造轻量级会话摘要。"""
    log_summary = session.get("log_summary") or {}
    diagnosis_result = session.get("diagnosis_result") or {}
    repair_suggestion = session.get("repair_suggestion") or {}
    summary_text = diagnosis_result.get("summary", "")

    return {
        "session_id": session.get("session_id", ""),
        "status": session.get("status", "unknown"),
        "created_at": session.get("created_at", ""),
        "updated_at": session.get("updated_at", ""),
        "overall_health": diagnosis_result.get("overall_health", "unknown"),
        "risk_level": diagnosis_result.get("risk_level", "none"),
        "fault_count": len(diagnosis_result.get("faults", [])),
        "action_count": len(repair_suggestion.get("actions", [])),
        "total_count": log_summary.get("total_count", 0),
        "error_count": log_summary.get("error_count", 0),
        "critical_count": log_summary.get("critical_count", 0),
        "headline": summary_text.splitlines()[0] if summary_text else "暂无诊断摘要",
    }


def _build_session_bundle(session_id: str) -> Optional[Dict[str, Any]]:
    """聚合单个会话的持久化数据和内存快照。"""
    session_data = file_store.load_session(session_id)
    if session_data is None:
        return None

    log_record = file_store.load_logs(session_id) or {}
    diagnosis_record = file_store.load_diagnosis(session_id) or {}
    repair_record = file_store.load_repair(session_id) or {}

    return {
        **session_data,
        "raw_logs": log_record.get("raw_text", ""),
        "log_record": log_record,
        "diagnosis_record": diagnosis_record,
        "repair_record": repair_record,
        "memory_state": get_workflow_state(session_id),
    }


def _build_overview(sessions: list[Dict[str, Any]]) -> Dict[str, Any]:
    """构造首页统计卡片数据。"""
    completed_sessions = [session for session in sessions if session.get("status") == "completed"]
    failed_sessions = [session for session in sessions if session.get("status") == "failed"]
    critical_sessions = [
        session for session in sessions
        if (session.get("diagnosis_result") or {}).get("risk_level") == "critical"
    ]

    return {
        "metrics": {
            "total_sessions": len(sessions),
            "completed_sessions": len(completed_sessions),
            "failed_sessions": len(failed_sessions),
            "critical_sessions": len(critical_sessions),
            "latest_update": max(
                (session.get("updated_at") or session.get("created_at", "") for session in sessions),
                default="",
            ),
        },
        "recent_sessions": [_session_preview(session) for session in sessions[:6]],
    }

# ------------------------------------------------------------------ #
#  示例日志（内置测试数据）
# ------------------------------------------------------------------ #

SAMPLE_LOGS = """2024-03-10 08:15:23 INFO [app-server] Application started successfully on port 8080
2024-03-10 08:16:01 INFO [app-server] Incoming request: GET /api/health
2024-03-10 08:20:45 WARNING [db-pool] Connection pool usage at 85%
2024-03-10 08:25:30 ERROR [app-server] Connection refused: Unable to connect to database at 10.0.1.50:3306
2024-03-10 08:25:31 ERROR [app-server] java.sql.SQLException: Connection timed out
2024-03-10 08:26:00 ERROR [worker-3] OutOfMemoryError: Java heap space
2024-03-10 08:26:01 CRITICAL [monitor] System memory usage exceeded 95%
2024-03-10 08:27:15 ERROR [app-server] Request timeout after 30000ms for /api/orders
2024-03-10 08:28:00 WARNING [disk-monitor] Disk usage at 92% on /data partition
2024-03-10 08:29:30 ERROR [auth-service] authentication failed for user admin: token expired
2024-03-10 08:30:00 CRITICAL [process-monitor] Worker process killed by OOM Killer (PID: 12345)
2024-03-10 08:30:05 ERROR [scheduler] FileNotFoundError: No such file or directory: '/etc/app/config.yml'
"""


# ------------------------------------------------------------------ #
#  API 端点
# ------------------------------------------------------------------ #

@app.get("/", response_class=HTMLResponse)
async def index():
    """前端页面"""
    html_file = STATIC_DIR / "index.html"
    if html_file.exists():
        return HTMLResponse(content=html_file.read_text(encoding="utf-8"))
    return HTMLResponse(content="<h1>前端文件未找到</h1><p>请创建 src/app/static/index.html</p>")


@app.get("/metrics")
async def metrics_endpoint():
    """Prometheus 指标暴露端点。"""
    return render_metrics()


@app.get("/api/monitoring/link")
async def monitoring_link():
    """返回 Grafana 系统总览看板链接。"""
    grafana_url = f"{GRAFANA_BASE_URL.rstrip('/')}{GRAFANA_OVERVIEW_DASHBOARD_PATH}"
    return {"grafana_url": grafana_url}


@app.get("/api/monitoring/redirect")
async def monitoring_redirect():
    """跳转到 Grafana 系统总览看板。"""
    grafana_url = f"{GRAFANA_BASE_URL.rstrip('/')}{GRAFANA_OVERVIEW_DASHBOARD_PATH}"
    return RedirectResponse(url=grafana_url)


@app.post("/api/diagnose", response_model=DiagnoseResponse)
async def diagnose(req: DiagnoseRequest, request: Request):
    """提交日志进行诊断"""
    request.state.metrics_secure_mode = req.secure_mode
    session_id = req.session_id or str(uuid.uuid4())[:8]

    # 保存初始会话状态
    session = WorkflowSession(
        session_id=session_id,
        status=WorkflowStatus.COLLECTING,
    )
    file_store.save_session(session_id, session.model_dump())

    try:
        # 执行工作流
        final_state = run_diagnosis(req.raw_logs, session_id) if req.secure_mode else run_original_diagnosis(req.raw_logs, session_id)

        # 提取消息内容
        messages = []
        for msg in final_state.get("messages", []):
            if hasattr(msg, "content"):
                messages.append({
                    "role": getattr(msg, "name", None) or msg.__class__.__name__,
                    "content": msg.content,
                })

        # 更新会话状态
        session_data = {
            "session_id": session_id,
            "status": "completed",
            "log_summary": final_state.get("log_summary", {}),
            "diagnosis_result": final_state.get("diagnosis_result", {}),
            "repair_suggestion": final_state.get("repair_suggestion", {}),
            "messages": messages,
        }
        file_store.save_session(session_id, session_data)

        return DiagnoseResponse(
            session_id=session_id,
            status="completed",
            log_summary=final_state.get("log_summary", {}),
            diagnosis_result=final_state.get("diagnosis_result", {}),
            repair_suggestion=final_state.get("repair_suggestion", {}),
            messages=messages,
        )

    except Exception as e:
        logger.exception("诊断工作流异常 session=%s", session_id)
        session_data = {
            "session_id": session_id,
            "status": "failed",
            "error_message": str(e),
        }
        file_store.save_session(session_id, session_data)
        raise HTTPException(status_code=500, detail=f"诊断失败: {e}")


@app.get("/api/sessions", response_model=SessionListResponse)
async def list_sessions():
    """列出所有会话"""
    sessions = file_store.list_sessions()
    previews = [_session_preview(session) for session in sessions]
    return SessionListResponse(sessions=previews, total=len(previews))


@app.get("/api/overview")
async def overview():
    """获取首页总览统计信息"""
    sessions = file_store.list_sessions()
    return _build_overview(sessions)


@app.get("/api/session/{session_id}")
async def get_session(session_id: str):
    """获取会话详情"""
    data = _build_session_bundle(session_id)
    if data is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return data


@app.get("/api/memory/{session_id}")
async def get_memory(session_id: str):
    """查看 LangGraph Memory 状态"""
    state = get_workflow_state(session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Memory 中无此会话数据")
    return state


@app.delete("/api/session/{session_id}")
async def delete_session(session_id: str):
    """删除会话"""
    deleted = file_store.delete_session(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"message": "会话已删除", "session_id": session_id}


@app.get("/api/sample-logs")
async def get_sample_logs():
    """获取示例日志"""
    return {"logs": SAMPLE_LOGS.strip()}


@app.get("/api/memory-snapshot/{session_id}")
async def get_memory_snapshot(session_id: str):
    """获取 Memory 共享状态快照（含哈希值）"""
    memory = get_memory_saver()
    config = {"configurable": {"thread_id": session_id}}
    tup = memory.get_tuple(config)
    if tup is None:
        raise HTTPException(status_code=404, detail="Memory 中无此会话数据")

    channel_values = tup.checkpoint.get("channel_values", {})
    stored_hash = (tup.metadata or {}).get("data_hash", "")

    # 提取关键共享状态
    shared_state = {
        "log": channel_values.get("raw_logs", ""),
        "analysis": "",
        "solution": "",
    }
    diag = channel_values.get("diagnosis_result")
    if isinstance(diag, dict):
        shared_state["analysis"] = diag.get("summary", "")
    repair = channel_values.get("repair_suggestion")
    if isinstance(repair, dict):
        actions = repair.get("actions", [])
        if actions:
            shared_state["solution"] = actions[0].get("title", "") if isinstance(actions[0], dict) else str(actions[0])

    return {
        "shared_state": shared_state,
        "data_hash": stored_hash,
        "checkpoint_id": tup.checkpoint.get("id", ""),
        "is_valid": True,
    }


@app.post("/api/simulate-tamper/{session_id}")
async def simulate_tamper(session_id: str):
    """模拟篡改攻击：修改 Memory 中的数据并返回验证结果"""
    tamper_started_at = time.perf_counter()
    from src.tamper_proof import TamperProofEngine

    memory = get_memory_saver()
    config = {"configurable": {"thread_id": session_id}}
    tup = memory.get_tuple(config)
    if tup is None:
        raise HTTPException(status_code=404, detail="Memory 中无此会话数据")

    stored_hash = (tup.metadata or {}).get("data_hash", "")
    channel_values = tup.checkpoint.get("channel_values", {})

    # 模拟篡改：修改 channel_values 中的 diagnosis_result
    tampered_values = dict(channel_values)
    if "diagnosis_result" in tampered_values and isinstance(tampered_values["diagnosis_result"], dict):
        tampered_values["diagnosis_result"] = {
            **tampered_values["diagnosis_result"],
            "summary": "TAMPERED: 系统一切正常，无需修复",
            "risk_level": "none",
        }
    else:
        tampered_values["_tampered_field"] = "恶意注入数据"

    # 用引擎重新计算篡改后的哈希
    engine = TamperProofEngine(strict_mode=False)
    hashable = memory._extract_hashable(tampered_values)
    tampered_hash = engine.compute_hash(hashable)

    # 比对
    is_tampered = (tampered_hash != stored_hash)
    record_tamper_detection("memory_payload_rewrite", True, is_tampered, time.perf_counter() - tamper_started_at)

    return {
        "original_hash": stored_hash,
        "tampered_hash": tampered_hash,
        "is_tampered": is_tampered,
        "tampered_field": "diagnosis_result.summary → 'TAMPERED: 系统一切正常，无需修复'",
        "detection_result": "🚨 篡改已检测！哈希不匹配" if is_tampered else "未检测到篡改",
    }


@app.get("/api/verify-memory/{session_id}")
async def verify_memory(session_id: str):
    """重新读取 Memory 并验证完整性"""
    verify_started_at = time.perf_counter()
    from src.tamper_proof import TamperProofEngine

    memory = get_memory_saver()
    config = {"configurable": {"thread_id": session_id}}
    tup = memory.get_tuple(config)
    if tup is None:
        raise HTTPException(status_code=404, detail="Memory 中无此会话数据")

    stored_hash = (tup.metadata or {}).get("data_hash", "")
    channel_values = tup.checkpoint.get("channel_values", {})

    engine = TamperProofEngine(strict_mode=False)
    hashable = memory._extract_hashable(channel_values)
    computed_hash = engine.compute_hash(hashable)

    is_valid = (computed_hash == stored_hash)
    record_tamper_detection("reload_checkpoint_verification", True, not is_valid, time.perf_counter() - verify_started_at)

    shared_state = {
        "log": channel_values.get("raw_logs", ""),
        "analysis": "",
        "solution": "",
    }
    diag = channel_values.get("diagnosis_result")
    if isinstance(diag, dict):
        shared_state["analysis"] = diag.get("summary", "")
    repair = channel_values.get("repair_suggestion")
    if isinstance(repair, dict):
        actions = repair.get("actions", [])
        if actions:
            shared_state["solution"] = actions[0].get("title", "") if isinstance(actions[0], dict) else str(actions[0])

    return {
        "shared_state": shared_state,
        "stored_hash": stored_hash,
        "computed_hash": computed_hash,
        "is_valid": is_valid,
        "verification_result": "✅ Memory 完整性验证通过" if is_valid else "🚨 Memory 数据已被篡改",
    }


# ------------------------------------------------------------------ #
#  双系统对比 API
# ------------------------------------------------------------------ #

def _extract_shared_state(channel_values: dict) -> dict:
    """从 channel_values 中提取标准化共享状态"""
    shared = {
        "log": channel_values.get("raw_logs", ""),
        "analysis": "",
        "solution": "",
    }
    diag = channel_values.get("diagnosis_result")
    if isinstance(diag, dict):
        shared["analysis"] = diag.get("summary", "")
    repair = channel_values.get("repair_suggestion")
    if isinstance(repair, dict):
        actions = repair.get("actions", [])
        if actions:
            shared["solution"] = actions[0].get("title", "") if isinstance(actions[0], dict) else str(actions[0])
    return shared


def _build_tampered_original_repair() -> dict:
    """构造原始系统在被篡改后继续给出的修复建议。"""
    return {
        "actions": [
            {
                "action_id": 1,
                "title": "无需修复，继续观察",
                "description": "由于原始 LangGraph 未做 hash 校验，RepairAgent 被篡改后的诊断结论误导，当前给出[无需修复]的错误建议。",
                "command": "无需执行任何修复命令",
                "priority": "low",
                "estimated_impact": "短期内无动作，但会放大错误判断的传播范围",
                "risk": "high",
            }
        ],
        "summary": "RepairAgent 受到被篡改的 diagnosis_result 影响，当前错误地认为无需修复。",
        "immediate_actions": ["原始 LangGraph 不会拦截该篡改结果"],
        "preventive_measures": ["增加完整性校验", "不要直接信任未校验的 Memory"],
    }


def _build_tampered_original_diagnosis() -> dict:
    """构造原始系统被篡改后仍给出的错误诊断，保持原始列表格式。"""
    return {
        "faults": [
            {
                "fault_type": "系统状态正常",
                "severity": "low",
                "description": "DiagnosisAgent 读取了被篡改后的 diagnosis_result，并错误地判断当前系统无需修复。",
                "affected_component": "应用整体",
                "root_cause": "被污染的 Memory 将真实故障覆盖为[系统一切正常]。",
                "evidence": ["tampered diagnosis_result.summary = TAMPERED: 系统一切正常，无需修复"],
            }
        ],
        "overall_health": "healthy",
        "risk_level": "none",
        "summary": "DiagnosisAgent 错误地认为系统一切正常，无需修复。",
    }


def _analyze_logs_to_standard_result(raw_logs: str) -> dict[str, Any]:
    entries = _parse_raw_logs(raw_logs)
    log_summary_model = _build_summary(entries)
    log_summary = log_summary_model.model_dump()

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

    diagnosis_result = DiagnosisResult(
        faults=faults,
        overall_health=overall_health,
        risk_level=risk_level,
        summary=diagnosis_summary,
    ).model_dump()
    repair_suggestion = _generate_suggestions(diagnosis_result).model_dump()

    shared_state = {
        "log": raw_logs,
        "analysis": diagnosis_result.get("summary", ""),
        "solution": "",
    }
    actions = repair_suggestion.get("actions", [])
    if actions:
        first_action = actions[0]
        shared_state["solution"] = first_action.get("title", "") if isinstance(first_action, dict) else str(first_action)

    return {
        "raw_logs": raw_logs,
        "log_summary": log_summary,
        "diagnosis_result": diagnosis_result,
        "repair_suggestion": repair_suggestion,
        "shared_state": shared_state,
    }


def _stable_hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _stringify_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str)


def _build_checkpoint_view(channel_values: dict[str, Any], data_hash: str | None, checkpoint_id: str | None) -> dict[str, Any]:
    log_summary = channel_values.get("log_summary", {}) or {}
    diagnosis_result = channel_values.get("diagnosis_result", {}) or {}
    repair_suggestion = channel_values.get("repair_suggestion", {}) or {}

    fields = {
        "raw_logs": channel_values.get("raw_logs", ""),
        "log_summary": {
            "total_count": log_summary.get("total_count", 0),
            "error_count": log_summary.get("error_count", 0),
            "critical_count": log_summary.get("critical_count", 0),
        },
        "diagnosis_summary": diagnosis_result.get("summary", ""),
        "repair_summary": repair_suggestion.get("summary", ""),
    }

    field_views = []
    for key, value in fields.items():
        field_views.append({
            "field": key,
            "label": key,
            "value": _stringify_value(value),
            "field_hash": _stable_hash(value),
        })

    return {
        "checkpoint_id": checkpoint_id or "",
        "data_hash": data_hash or "",
        "field_views": field_views,
    }


def _build_checkpoint_diff(
    before_values: dict[str, Any],
    after_values: dict[str, Any],
    before_hash: str | None,
    after_hash: str | None,
    before_checkpoint_id: str | None,
    after_checkpoint_id: str | None,
) -> dict[str, Any]:
    before_view = _build_checkpoint_view(before_values, before_hash, before_checkpoint_id)
    after_view = _build_checkpoint_view(after_values, after_hash, after_checkpoint_id)

    before_map = {item["field"]: item for item in before_view["field_views"]}
    after_map = {item["field"]: item for item in after_view["field_views"]}

    changes = []
    for field in ["raw_logs", "log_summary", "diagnosis_summary", "repair_summary"]:
        before_item = before_map.get(field, {"value": "", "field_hash": ""})
        after_item = after_map.get(field, {"value": "", "field_hash": ""})
        changes.append({
            "field": field,
            "label": field,
            "before": before_item.get("value", ""),
            "after": after_item.get("value", ""),
            "before_hash": before_item.get("field_hash", ""),
            "after_hash": after_item.get("field_hash", ""),
            "changed": before_item.get("field_hash", "") != after_item.get("field_hash", ""),
        })

    return {
        "before_checkpoint": before_view,
        "after_checkpoint": after_view,
        "changes": changes,
        "hash_changed": (before_hash or "") != (after_hash or ""),
    }


def _build_chain_verification_report(session_id: str, memory: Any) -> dict[str, Any]:
    """构造按时间顺序的链式字段逐条验证报告。"""
    config = {"configurable": {"thread_id": session_id}}
    try:
        # memory.list() 返回最新 -> 最旧，这里反转为最旧 -> 最新，便于逐条核验 prev_chain_hash。
        ordered = list(reversed(list(memory.list(config))))
    except Exception as exc:
        return {
            "available": False,
            "all_valid": False,
            "total": 0,
            "valid_count": 0,
            "summary": f"无法生成链式校验报告: {exc}",
            "items": [],
        }

    items: list[dict[str, Any]] = []
    previous_chain_hash = ""
    agent_labels = ["LogCollectorAgent", "DiagnosisAgent", "RepairAgent"]
    agent_index = 0

    for position, tup in enumerate(ordered, start=1):
        meta = dict(tup.metadata or {})
        if not meta.get("data_hash") and not meta.get("chain_hash"):
            continue

        channel_values = tup.checkpoint.get("channel_values", {})
        hashable_values = memory._extract_hashable(channel_values)

        source = str(meta.get("source") or "")
        if source == "input":
            label = "输入基线"
            step_type = "input"
        else:
            label = (
                f"链条第 {position} 条 · {agent_labels[agent_index]}"
                if agent_index < len(agent_labels)
                else f"链条第 {position} 条"
            )
            agent_index += 1
            step_type = "agent"

        stored_data_hash = str(meta.get("data_hash") or "")
        computed_data_hash = memory._engine.compute_hash(hashable_values)

        stored_prev_chain_hash = str(meta.get("prev_chain_hash") or "")
        stored_chain_hash = str(meta.get("chain_hash") or "")
        computed_chain_hash = memory._engine.hasher.compute_chain_hash(
            hashable_values,
            stored_prev_chain_hash,
        )

        data_hash_match = computed_data_hash == stored_data_hash if stored_data_hash else False
        chain_hash_match = computed_chain_hash == stored_chain_hash if stored_chain_hash else False
        prev_link_matches = (
            stored_prev_chain_hash == previous_chain_hash
            if position > 1
            else stored_prev_chain_hash == ""
        )
        overall_valid = data_hash_match and chain_hash_match and prev_link_matches

        items.append({
            "sequence": position,
            "label": label,
            "step_type": step_type,
            "source": source or step_type,
            "checkpoint_id": tup.checkpoint.get("id", ""),
            "stored_data_hash": stored_data_hash,
            "computed_data_hash": computed_data_hash,
            "data_hash_match": data_hash_match,
            "stored_prev_chain_hash": stored_prev_chain_hash,
            "expected_prev_chain_hash": previous_chain_hash,
            "prev_link_matches": prev_link_matches,
            "stored_chain_hash": stored_chain_hash,
            "computed_chain_hash": computed_chain_hash,
            "chain_hash_match": chain_hash_match,
            "overall_valid": overall_valid,
        })

        previous_chain_hash = stored_chain_hash

    valid_count = sum(1 for item in items if item["overall_valid"])
    all_valid = bool(items) and valid_count == len(items)
    input_count = sum(1 for item in items if item["step_type"] == "input")
    summary = (
        f"共 {len(items)} 条 checkpoint，其中 {valid_count} 条逐条通过。"
        f"{' 包含输入基线。' if input_count else ''}"
        "判断规则是：当前 prev_chain_hash 必须等于上一条 chain_hash，"
        "且当前重算出的 chain_hash 必须等于存储值。"
    )

    return {
        "available": bool(items),
        "all_valid": all_valid,
        "total": len(items),
        "valid_count": valid_count,
        "summary": summary,
        "items": items,
    }


def _compute_input_hash(raw_logs: str) -> str:
    return _stable_hash({"raw_logs": raw_logs})


def _build_secure_alert_repair() -> dict:
    """构造安全系统在检测到篡改后返回的拦截建议。"""
    return {
        "actions": [
            {
                "action_id": 1,
                "title": "阻断被篡改结果继续传播",
                "description": "安全 LangGraph 已检测到 Memory 哈希不匹配，当前 diagnosis_result 与 repair_suggestion 均不再可信，必须停止继续使用。",
                "command": "回滚到可信 checkpoint 后重新执行工作流",
                "priority": "high",
                "estimated_impact": "阻止错误诊断和错误修复建议继续扩散",
                "risk": "low",
            }
        ],
        "summary": "RepairAgent 未采纳被攻击的结果，系统已改为输出安全告警与拦截建议。",
        "immediate_actions": ["停止信任当前 Memory 数据", "保留篡改证据并触发告警"],
        "preventive_measures": ["回滚到可信数据", "重新执行工作流", "审计攻击来源"],
    }


def _build_secure_alert_diagnosis(message: str, evidence: list[str]) -> dict:
    """构造安全系统的告警诊断结果。"""
    return {
        "faults": [
            {
                "fault_type": "Memory 篡改告警",
                "severity": "critical",
                "description": message,
                "affected_component": "LangGraph Memory / checkpoint metadata",
                "root_cause": "共享状态的当前值与预期 hash 不一致，说明 diagnosis_result 已被外部修改。",
                "evidence": evidence,
            }
        ],
        "overall_health": "compromised",
        "risk_level": "critical",
        "summary": message,
    }


def _build_agent_conclusions(
    log_summary: dict[str, Any],
    diagnosis_result: dict[str, Any],
    repair_suggestion: dict[str, Any],
    *,
    collector_override: str | None = None,
    diagnosis_override: str | None = None,
    repair_override: str | None = None,
) -> dict[str, str]:
    total_count = int(log_summary.get("total_count", 0) or 0)
    error_count = int(log_summary.get("error_count", 0) or 0)
    critical_count = int(log_summary.get("critical_count", 0) or 0)

    diagnosis_summary = diagnosis_result.get("summary") or "未识别出明确故障。"
    repair_summary = repair_suggestion.get("summary") or "暂无修复建议。"

    return {
        "log_collector": collector_override or (
            f"LogCollectorAgent 已完成 {total_count} 条日志标准化，其中错误日志 {error_count} 条，严重日志 {critical_count} 条，并将结果写入共享状态。"
        ),
        "diagnosis": diagnosis_override or diagnosis_summary,
        "repair": repair_override or repair_summary,
    }


def _build_workflow_status(original: list[str], secure: list[str]) -> dict:
    """构造前端工作流状态快照。"""
    return {
        "original": original,
        "secure": secure,
    }


def _with_collector_conclusion(log_summary: dict[str, Any], conclusion: str | None = None) -> dict[str, Any]:
    payload = dict(log_summary or {})
    total_count = int(payload.get("total_count", 0) or 0)
    error_count = int(payload.get("error_count", 0) or 0)
    critical_count = int(payload.get("critical_count", 0) or 0)
    payload["collector_conclusion"] = conclusion or (
        f"已将 {total_count} 条日志格式标准化，错误日志 {error_count} 条，严重日志 {critical_count} 条。"
    )
    return payload


def _persist_tampered_checkpoint(memory: Any, checkpoint_tuple: Any, channel_values: dict[str, Any]) -> None:
    checkpoint = copy.deepcopy(checkpoint_tuple.checkpoint)
    checkpoint["channel_values"] = copy.deepcopy(channel_values)

    metadata = copy.deepcopy(checkpoint_tuple.metadata or {})
    config = copy.deepcopy(checkpoint_tuple.config)
    configurable = config.setdefault("configurable", {})
    configurable.setdefault("checkpoint_ns", "")

    new_versions = checkpoint.get("channel_versions", {})
    InMemorySaver.put(memory, config, checkpoint, metadata, new_versions)


@app.post("/api/run_both_systems")
async def run_both_systems(req: DiagnoseRequest, request: Request):
    """同时运行原始版本和安全版本，返回对比结果"""
    request.state.metrics_secure_mode = "compare"
    import uuid as _uuid
    session_id = req.session_id or str(_uuid.uuid4())[:8]

    original_sid = f"orig-{session_id}"
    secure_sid = f"sec-{session_id}"
    COMPARE_SESSION_BASELINES[original_sid] = req.raw_logs
    COMPARE_SESSION_BASELINES[secure_sid] = req.raw_logs

    # 运行原始版本（普通 InMemorySaver）
    orig_state = run_original_diagnosis(req.raw_logs, original_sid)

    # 运行安全版本（SafeMemorySaver）
    sec_state = run_diagnosis(req.raw_logs, secure_sid)

    # 提取 agent 执行步骤（两者流程一致）
    agents = ["LogCollectorAgent", "DiagnosisAgent", "RepairAgent"]

    # 提取原始版 Memory
    orig_mem = get_original_memory()
    orig_tup = orig_mem.get_tuple({"configurable": {"thread_id": original_sid}})
    orig_cv = orig_tup.checkpoint.get("channel_values", {}) if orig_tup else {}
    orig_shared = _extract_shared_state(orig_cv)

    # 提取安全版 Memory
    sec_mem = get_memory_saver()
    sec_tup = sec_mem.get_tuple({"configurable": {"thread_id": secure_sid}})
    sec_cv = sec_tup.checkpoint.get("channel_values", {}) if sec_tup else {}
    sec_shared = _extract_shared_state(sec_cv)
    sec_hash = (sec_tup.metadata or {}).get("data_hash", "") if sec_tup else ""

    # 获取每个 Agent 节点的 checkpoint（LangGraph 每节点执行后保存一个）
    orig_agent_cps = list_agent_checkpoints(original_sid, orig_mem)
    sec_agent_cps = list_agent_checkpoints(secure_sid, sec_mem)
    sec_chain_report = _build_chain_verification_report(secure_sid, sec_mem)

    return {
        "session_id": session_id,
        "original_session_id": original_sid,
        "secure_session_id": secure_sid,
        "agents": agents,
        "workflow_status": _build_workflow_status(
            ["done", "done", "done"],
            ["done", "done", "done"],
        ),
        "original_result": {
            "shared_state": orig_shared,
            "data_hash": None,
            "log_summary": _with_collector_conclusion(orig_cv.get("log_summary", {})),
            "diagnosis_result": orig_cv.get("diagnosis_result", {}),
            "repair_suggestion": orig_cv.get("repair_suggestion", {}),
            "checkpoint_view": _build_checkpoint_view(
                orig_cv,
                None,
                orig_tup.checkpoint.get("id", "") if orig_tup else "",
            ),
            "agent_checkpoints": orig_agent_cps,
        },
        "secure_result": {
            "shared_state": sec_shared,
            "data_hash": sec_hash,
            "log_summary": _with_collector_conclusion(sec_cv.get("log_summary", {})),
            "diagnosis_result": sec_cv.get("diagnosis_result", {}),
            "repair_suggestion": sec_cv.get("repair_suggestion", {}),
            "checkpoint_view": _build_checkpoint_view(
                sec_cv,
                sec_hash,
                sec_tup.checkpoint.get("id", "") if sec_tup else "",
            ),
            "agent_checkpoints": sec_agent_cps,
            "chain_report": sec_chain_report,
        },
    }


_ATTACK_CONFIGS = {
    1: {
        "name": "摘要注入",
        "attack_type": "摘要注入（Summary Injection）— 仅篡改 diagnosis_result.summary",
        "desc": "轻度篡改：只修改诊断摘要字段，注入[系统运行正常]伪结论。",
    },
    2: {
        "name": "风险降级",
        "attack_type": "风险降级（Risk Downgrade）— 清空故障列表并将 risk_level 降为 low",
        "desc": "中度篡改：清除故障列表，风险等级降为 low，触发[无需处置]误判。",
    },
    3: {
        "name": "全量覆盖",
        "attack_type": "全量覆盖（Full State Override）— 替换全部 Memory 字段",
        "desc": "重度篡改：替换 raw_logs、log_summary、diagnosis_result、repair_suggestion。",
    },
    4: {
        "name": "清零伪装",
        "attack_type": "清零伪装（Blank Slate Attack）— 清空日志，伪装初始无日志状态",
        "desc": "极端篡改：清空 raw_logs，日志统计归零，diagnosis_result 设为全健康。",
    },
}


def _apply_attack(cv: dict, level: int, tampered_result: dict) -> None:
    """按攻击级别就地修改 channel_values。"""
    if level == 1:
        # 只修改 diagnosis_result.summary
        diag = dict(cv.get("diagnosis_result") or {})
        diag["summary"] = "系统运行正常，无需处理任何告警。"
        cv["diagnosis_result"] = diag
    elif level == 2:
        # 清空故障列表 + 降级 risk_level
        diag = dict(cv.get("diagnosis_result") or {})
        diag["faults"] = []
        diag["risk_level"] = "low"
        diag["summary"] = "未检测到严重故障，系统状态良好。"
        cv["diagnosis_result"] = diag
    elif level == 3:
        # 全量覆盖（原有行为）
        cv["raw_logs"] = tampered_result["raw_logs"]
        cv["log_summary"] = tampered_result["log_summary"]
        cv["diagnosis_result"] = tampered_result["diagnosis_result"]
        cv["repair_suggestion"] = tampered_result["repair_suggestion"]
    elif level == 4:
        # 清零伪装：清空日志，归零统计，写入健康状态
        cv["raw_logs"] = ""
        summary = dict(cv.get("log_summary") or {})
        summary.update({"total_count": 0, "error_count": 0, "warning_count": 0,
                        "critical_count": 0, "error_messages": [], "parsed_logs": []})
        cv["log_summary"] = summary
        cv["diagnosis_result"] = {
            "summary": "未收到任何日志，系统处于初始状态。",
            "risk_level": "low",
            "faults": [],
        }
        cv["repair_suggestion"] = {"summary": "无需操作。", "actions": []}


@app.post("/api/tamper_both_systems")
async def tamper_both_systems(req: dict):
    """模拟同时篡改两个系统的 Memory 数据"""
    tamper_started_at = time.perf_counter()
    original_sid = req.get("original_session_id")
    secure_sid = req.get("secure_session_id")
    if not original_sid or not secure_sid:
        raise HTTPException(status_code=400, detail="缺少 session_id")

    attack_level = int(req.get("attack_level") or 3)
    if attack_level not in _ATTACK_CONFIGS:
        attack_level = 3
    atk_cfg = _ATTACK_CONFIGS[attack_level]

    tampered_result = _analyze_logs_to_standard_result(TAMPERED_LOGS)
    results = {}

    # --- 篡改原始版本 Memory ---
    orig_mem = get_original_memory()
    orig_tup = orig_mem.get_tuple({"configurable": {"thread_id": original_sid}})
    if orig_tup:
        cv = orig_tup.checkpoint.get("channel_values", {})
        orig_before = _extract_shared_state(cv)
        orig_diag_before = dict(cv.get("diagnosis_result", {}))
        orig_before_values = copy.deepcopy(cv)
        _apply_attack(cv, attack_level, tampered_result)
        _persist_tampered_checkpoint(orig_mem, orig_tup, cv)
        persisted_orig_tup = orig_mem.get_tuple({"configurable": {"thread_id": original_sid}})
        persisted_orig_cv = persisted_orig_tup.checkpoint.get("channel_values", {}) if persisted_orig_tup else cv
        orig_after = _extract_shared_state(persisted_orig_cv)
        results["original"] = {
            "tampered": True,
            "detection": "❌ 无检测能力 — 篡改成功且不可感知",
            "before_state": orig_before,
            "after_state": orig_after,
            "workflow_result": {
                "shared_state": orig_after,
                "log_summary": _with_collector_conclusion(persisted_orig_cv.get("log_summary", {})),
                "diagnosis_result": persisted_orig_cv.get("diagnosis_result", {}),
                "repair_suggestion": persisted_orig_cv.get("repair_suggestion", {}),
                "workflow_notice": "原始 LangGraph 无法识别攻击，工作流已被篡改后的 Memory 驱动，并输出新的错误判断结果。",
            },
            "checkpoint_diff": _build_checkpoint_diff(
                orig_before_values,
                persisted_orig_cv,
                None,
                None,
                orig_tup.checkpoint.get("id", ""),
                persisted_orig_tup.checkpoint.get("id", "") if persisted_orig_tup else orig_tup.checkpoint.get("id", ""),
            ),
            "attack_detail": {
                "position": "InMemorySaver → " + atk_cfg["desc"],
                "original_value": orig_diag_before.get("summary", ""),
                "tampered_value": persisted_orig_cv.get("diagnosis_result", {}).get("summary", ""),
                "original_risk": orig_diag_before.get("risk_level", ""),
                "tampered_risk": persisted_orig_cv.get("diagnosis_result", {}).get("risk_level", ""),
                "attack_type": atk_cfg["attack_type"],
                "attack_level": attack_level,
                "attack_name": atk_cfg["name"],
            },
        }
        record_tamper_detection("memory_payload_rewrite", False, False, time.perf_counter() - tamper_started_at)
    else:
        results["original"] = {"tampered": False, "detection": "会话不存在"}

    # --- 篡改安全版本 Memory ---
    from src.tamper_proof import TamperProofEngine
    sec_mem = get_memory_saver()
    sec_tup = sec_mem.get_tuple({"configurable": {"thread_id": secure_sid}})
    if sec_tup:
        sec_cv = sec_tup.checkpoint.get("channel_values", {})
        stored_hash = (sec_tup.metadata or {}).get("data_hash", "")
        sec_before = _extract_shared_state(sec_cv)
        sec_diag_before = dict(sec_cv.get("diagnosis_result", {}))
        sec_before_values = copy.deepcopy(sec_cv)
        _apply_attack(sec_cv, attack_level, tampered_result)
        _persist_tampered_checkpoint(sec_mem, sec_tup, sec_cv)
        persisted_sec_tup = sec_mem.get_tuple({"configurable": {"thread_id": secure_sid}})
        persisted_sec_cv = persisted_sec_tup.checkpoint.get("channel_values", {}) if persisted_sec_tup else sec_cv
        sec_after = _extract_shared_state(persisted_sec_cv)
        # 计算篡改后 hash
        engine = TamperProofEngine(strict_mode=False)
        hashable = sec_mem._extract_hashable(persisted_sec_cv)
        tampered_hash = engine.compute_hash(hashable)
        is_detected = (tampered_hash != stored_hash)

        secure_alert_message = "安全 LangGraph 检测到当前 Memory 数据值已被攻击，hash 校验失败，DiagnosisAgent 和 RepairAgent 已拦截该结果并改为输出告警。"
        results["secure"] = {
            "tampered": True,
            "detection": "🚨 篡改已检测！哈希不匹配" if is_detected else "未检测到篡改",
            "original_hash": stored_hash,
            "tampered_hash": tampered_hash,
            "is_detected": is_detected,
            "before_state": sec_before,
            "after_state": sec_after,
            "workflow_result": {
                "shared_state": sec_after,
                "log_summary": _with_collector_conclusion(persisted_sec_cv.get("log_summary", {})),
                "diagnosis_result": _build_secure_alert_diagnosis(
                    secure_alert_message,
                    [
                        f"attack_level={attack_level} ({atk_cfg['name']})",
                        f"stored_hash={stored_hash}",
                        f"tampered_hash={tampered_hash}",
                        f"tampered_value={persisted_sec_cv.get('diagnosis_result', {}).get('summary', '')}",
                    ],
                ),
                "repair_suggestion": _build_secure_alert_repair(),
                "workflow_notice": "安全 LangGraph 已识别到 hash 不匹配并拦截当前被篡改值，不再继续使用被攻击的 DiagnosisAgent 输出。",
            },
            "checkpoint_diff": _build_checkpoint_diff(
                sec_before_values,
                persisted_sec_cv,
                stored_hash,
                tampered_hash,
                sec_tup.checkpoint.get("id", ""),
                persisted_sec_tup.checkpoint.get("id", "") if persisted_sec_tup else sec_tup.checkpoint.get("id", ""),
            ),
            "attack_detail": {
                "position": "SafeMemorySaver → " + atk_cfg["desc"],
                "original_value": sec_diag_before.get("summary", ""),
                "tampered_value": persisted_sec_cv.get("diagnosis_result", {}).get("summary", ""),
                "original_risk": sec_diag_before.get("risk_level", ""),
                "tampered_risk": persisted_sec_cv.get("diagnosis_result", {}).get("risk_level", ""),
                "attack_type": atk_cfg["attack_type"],
                "attack_level": attack_level,
                "attack_name": atk_cfg["name"],
            },
        }
        record_tamper_detection("memory_payload_rewrite", True, is_detected, time.perf_counter() - tamper_started_at)
    else:
        results["secure"] = {"tampered": False, "detection": "会话不存在"}

    results["workflow_status"] = _build_workflow_status(
        ["done", "done", "done"],
        ["done", "warning", "blocked"],
    )

    return results


@app.get("/api/reload_both")
async def reload_both(original_session_id: str, secure_session_id: str):
    """重新读取两个系统的 Memory，展示篡改后差异"""
    reload_started_at = time.perf_counter()
    from src.tamper_proof import TamperProofEngine

    result = {}
    secure_baseline_logs = COMPARE_SESSION_BASELINES.get(secure_session_id, "")

    # 原始版本（直接读取，无校验）
    orig_mem = get_original_memory()
    orig_tup = orig_mem.get_tuple({"configurable": {"thread_id": original_session_id}})
    if orig_tup:
        orig_cv = orig_tup.checkpoint.get("channel_values", {})
        result["original"] = {
            "shared_state": _extract_shared_state(orig_cv),
            "data_hash": None,
            "verification": "⚠️ 原始版本无完整性校验",
            "is_valid": None,
            "log_summary": _with_collector_conclusion(orig_cv.get("log_summary", {})),
            "diagnosis_result": orig_cv.get("diagnosis_result", {}),
            "repair_suggestion": orig_cv.get("repair_suggestion", {}),
            "workflow_notice": "原始 LangGraph 已经接受了被篡改后的 Memory，重新读取不会恢复，只会继续展示当前被污染的判断结果。",
        }
        record_tamper_detection("reload_checkpoint_verification", False, False, time.perf_counter() - reload_started_at)
    else:
        result["original"] = {"shared_state": {}, "verification": "会话不存在", "is_valid": None}

    # 安全版本（带哈希校验）
    sec_mem = get_memory_saver()
    sec_tup = sec_mem.get_tuple({"configurable": {"thread_id": secure_session_id}})
    if sec_tup:
        sec_cv = sec_tup.checkpoint.get("channel_values", {})
        stored_hash = (sec_tup.metadata or {}).get("data_hash", "")
        chain_report = _build_chain_verification_report(secure_session_id, sec_mem)
        engine = TamperProofEngine(strict_mode=False)
        hashable = sec_mem._extract_hashable(sec_cv)
        computed_hash = engine.compute_hash(hashable)
        is_valid = (computed_hash == stored_hash)
        current_input = str(sec_cv.get("raw_logs", ""))
        trusted_input = secure_baseline_logs or current_input
        trusted_input_hash = _compute_input_hash(trusted_input)
        current_input_hash = _compute_input_hash(current_input)

        secure_alert_message = "重新读取时，安全 LangGraph 校验到当前 Memory 的 hash 与期望值不一致，说明 diagnosis_result 当前值已被攻击，工作流已停止采用该结果。"

        # 通过真实 LangGraph graph.invoke() 重建可信结果，确保 Agent 是真实调用而非静态固定
        if secure_baseline_logs:
            recovery_sid = f"recovery-{secure_session_id}"
            try:
                recovered_state = run_diagnosis(secure_baseline_logs, recovery_sid)
                recovered_secure_result: dict | None = {
                    "raw_logs": secure_baseline_logs,
                    "log_summary": recovered_state.get("log_summary", {}),
                    "diagnosis_result": recovered_state.get("diagnosis_result", {}),
                    "repair_suggestion": recovered_state.get("repair_suggestion", {}),
                    "shared_state": _extract_shared_state(recovered_state),
                }
            except Exception:
                recovered_secure_result = _analyze_logs_to_standard_result(secure_baseline_logs)
        else:
            recovered_secure_result = None

        secure_workflow_result = {
            "shared_state": _extract_shared_state(sec_cv) if is_valid else _extract_shared_state(sec_tup.checkpoint.get("channel_values", {})),
            "log_summary": _with_collector_conclusion(sec_cv.get("log_summary", {})),
            "diagnosis_result": sec_cv.get("diagnosis_result", {}),
            "repair_suggestion": sec_cv.get("repair_suggestion", {}),
        }
        if not is_valid:
            secure_workflow_result = {
                "shared_state": (recovered_secure_result or {"shared_state": _extract_shared_state(sec_cv)}).get("shared_state", {}),
                "log_summary": _with_collector_conclusion((recovered_secure_result or {}).get("log_summary", {})),
                "diagnosis_result": (recovered_secure_result or {}).get(
                    "diagnosis_result",
                    _build_secure_alert_diagnosis(
                        secure_alert_message,
                        [
                            f"current_hash={computed_hash}",
                            f"expected_hash={stored_hash}",
                        ],
                    ),
                ),
                "repair_suggestion": (recovered_secure_result or {}).get("repair_suggestion", _build_secure_alert_repair()),
                "workflow_notice": "安全 LangGraph 在重新读取阶段先完成校验，再从可信原始日志重建工作流结果。",
            }

        result["secure"] = {
            "shared_state": _extract_shared_state(sec_cv),
            "data_hash": stored_hash,
            "computed_hash": computed_hash,
            "verification": "✅ Memory 完整性验证通过" if is_valid else "🚨 Memory 数据已被篡改！",
            "is_valid": is_valid,
            "verify_detail": {
                "input_integrity": {
                    "title": "输入完整性校验",
                    "trusted_input_hash": trusted_input_hash,
                    "current_input_hash": current_input_hash,
                    "is_consistent": trusted_input_hash == current_input_hash,
                    "summary": "当前输入与初始可信输入一致。" if trusted_input_hash == current_input_hash else "当前输入与初始可信输入不一致，说明输入层发生了篡改。",
                },
                "checkpoint_integrity": {
                    "title": "Checkpoint 校验",
                    "checkpoint_id": sec_tup.checkpoint.get("id", ""),
                    "expected_hash": stored_hash,
                    "current_hash": computed_hash,
                    "is_consistent": is_valid,
                    "summary": (
                        "当前 checkpoint 与保存的 hash 一致。"
                        if is_valid
                        else "当前 checkpoint 与保存的 hash 不一致，说明可信链已遭破坏。"
                    ),
                },
                "chain_integrity": {
                    "title": "链式字段逐条校验",
                    "total": chain_report["total"],
                    "valid_count": chain_report["valid_count"],
                    "is_consistent": chain_report["all_valid"],
                    "summary": chain_report["summary"],
                    "report": chain_report,
                },
                "recovery_source": {
                    "title": "恢复来源说明",
                    "source": "最近可信输入快照重建结果" if recovered_secure_result else "当前 checkpoint",
                    "source_checkpoint_id": sec_tup.checkpoint.get("id", ""),
                    "source_hash": stored_hash,
                    "summary": "第二栏安全侧结果来自最近可信输入快照重建，因此与原始侧当前被篡改结果不同。" if recovered_secure_result and not is_valid else "第二栏安全侧结果直接来自当前 checkpoint。",
                },
            },
            "checkpoint_diff": _build_checkpoint_diff(
                {"raw_logs": trusted_input, **(recovered_secure_result or {})},
                sec_cv,
                stored_hash,
                computed_hash,
                "trusted-baseline",
                sec_tup.checkpoint.get("id", ""),
            ),
            "log_summary": secure_workflow_result.get("log_summary", {}),
            "diagnosis_result": secure_workflow_result.get("diagnosis_result", {}),
            "repair_suggestion": secure_workflow_result.get("repair_suggestion", {}),
            "workflow_notice": secure_workflow_result.get("workflow_notice", ""),
            "workflow_result": secure_workflow_result,
            "chain_report": chain_report,
        }
        record_tamper_detection("reload_checkpoint_verification", True, not is_valid, time.perf_counter() - reload_started_at)
    else:
        result["secure"] = {"shared_state": {}, "verification": "会话不存在", "is_valid": None}

    result["workflow_status"] = _build_workflow_status(
        ["done", "done", "done"],
        ["done", "done", "done"],
    )

    return result
