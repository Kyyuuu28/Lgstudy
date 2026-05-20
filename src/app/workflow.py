"""
应用层 - LangGraph 工作流编排

将三个 Agent 编排为 LangGraph StateGraph：
  LogCollectorAgent → DiagnosisAgent → RepairAgent

每一步通过 SafeMemorySaver 写入 Memory，带防篡改校验。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, Optional

from langchain_core.messages import HumanMessage
from langgraph.graph import StateGraph, END

from src.core import SafeMemorySaver, EnhancedState, ObservedInMemorySaver
from src.app.agents import log_collector_node, diagnosis_node, repair_node
from src.monitoring import observe_workflow

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ #
#  自定义 State —— 包含运维流程所需的全部字段
# ------------------------------------------------------------------ #

class OpsState(EnhancedState, total=False):
    """运维诊断工作流 State

    继承 EnhancedState（messages + data_hash），扩展运维字段。
    """
    raw_logs: str
    log_summary: dict
    diagnosis_result: dict
    repair_suggestion: dict
    workflow_status: str
    session_id: str


# ------------------------------------------------------------------ #
#  构建 LangGraph 图
# ------------------------------------------------------------------ #

def build_ops_graph(memory: Optional[SafeMemorySaver] = None) -> Any:
    """构建运维诊断工作流图

    流程：
      START → log_collector → diagnosis → repair → END

    Args:
        memory: SafeMemorySaver 实例，None 则自动创建

    Returns:
        编译后的 LangGraph 可执行图
    """
    if memory is None:
        memory = SafeMemorySaver(strict_mode=False)

    builder = StateGraph(OpsState)

    # 添加节点
    builder.add_node("log_collector", log_collector_node)
    builder.add_node("diagnosis", diagnosis_node)
    builder.add_node("repair", repair_node)

    # 定义边
    builder.set_entry_point("log_collector")
    builder.add_edge("log_collector", "diagnosis")
    builder.add_edge("diagnosis", "repair")
    builder.add_edge("repair", END)

    graph = builder.compile(checkpointer=memory)
    return graph


# ------------------------------------------------------------------ #
#  执行工作流
# ------------------------------------------------------------------ #

# 模块级共享实例
_memory_saver: Optional[SafeMemorySaver] = None
_ops_graph: Optional[Any] = None
_original_memory: Optional[ObservedInMemorySaver] = None
_original_graph: Optional[Any] = None


def get_memory_saver() -> SafeMemorySaver:
    """获取全局 SafeMemorySaver 实例"""
    global _memory_saver
    if _memory_saver is None:
        _memory_saver = SafeMemorySaver(strict_mode=False)
    return _memory_saver


def get_ops_graph() -> Any:
    """获取全局编译后的图实例"""
    global _ops_graph
    if _ops_graph is None:
        _ops_graph = build_ops_graph(get_memory_saver())
    return _ops_graph


def get_original_memory() -> ObservedInMemorySaver:
    """获取全局原始 InMemorySaver 实例（无安全校验）"""
    global _original_memory
    if _original_memory is None:
        _original_memory = ObservedInMemorySaver()
    return _original_memory


def get_original_graph() -> Any:
    """获取原始版本编译图（使用 InMemorySaver）"""
    global _original_graph
    if _original_graph is None:
        _original_graph = build_ops_graph(get_original_memory())
    return _original_graph


def run_diagnosis(raw_logs: str, session_id: Optional[str] = None) -> Dict[str, Any]:
    """执行完整的运维诊断工作流

    Args:
        raw_logs: 原始日志文本
        session_id: 会话 ID，None 则自动生成

    Returns:
        工作流最终 State
    """
    if not session_id:
        session_id = str(uuid.uuid4())[:8]

    graph = get_ops_graph()

    # 初始 State
    initial_state = {
        "messages": [HumanMessage(content=f"请分析以下日志:\n{raw_logs[:200]}...")],
        "raw_logs": raw_logs,
        "session_id": session_id,
        "workflow_status": "pending",
        "log_summary": {},
        "diagnosis_result": {},
        "repair_suggestion": {},
    }

    # LangGraph 配置（thread_id 用于 Memory 隔离）
    config = {"configurable": {"thread_id": session_id}}

    logger.info("开始运维诊断工作流 session=%s", session_id)

    # 执行图
    with observe_workflow("diagnose", True):
        final_state = graph.invoke(initial_state, config=config)

    logger.info("工作流完成 session=%s status=%s",
                session_id, final_state.get("workflow_status"))

    return final_state


def get_workflow_state(session_id: str) -> Optional[Dict[str, Any]]:
    """获取工作流的 Memory State（从 SafeMemorySaver 读取）

    Args:
        session_id: 会话 ID

    Returns:
        CheckpointTuple 或 None
    """
    memory = get_memory_saver()
    config = {"configurable": {"thread_id": session_id}}
    tup = memory.get_tuple(config)
    if tup is None:
        return None
    return {
        "checkpoint_id": tup.checkpoint.get("id", ""),
        "channel_values": tup.checkpoint.get("channel_values", {}),
        "metadata": dict(tup.metadata) if tup.metadata else {},
    }


def list_agent_checkpoints(session_id: str, memory=None) -> list[dict]:
    """返回每个 Agent 节点执行后的 LangGraph checkpoint（UI 步骤 1/2/3）。

    LangGraph 每执行一个节点就保存一个 checkpoint，list() 返回顺序为最新→最旧。
    跳过 source="input" 的初始状态后，顺序为：
      index 0 = repair 节点之后（UI step 3）
      index 1 = diagnosis 节点之后（UI step 2）
      index 2 = log_collector 节点之后（UI step 1）

    Args:
        session_id: LangGraph thread_id（会话 ID）
        memory: checkpoint 存储实例，None 则使用全局 SafeMemorySaver

    Returns:
        列表，每项包含 ui_step / checkpoint_id / data_hash
    """
    if memory is None:
        memory = get_memory_saver()
    config: dict = {"configurable": {"thread_id": session_id}}
    try:
        all_cps = list(memory.list(config))
    except Exception:
        return []

    # 过滤掉初始状态（LangGraph 写入的 source="input" checkpoint）
    node_cps = [
        tup for tup in all_cps
        if (tup.metadata or {}).get("source") != "input"
    ]
    # node_cps 最新在前：[repair(0), diagnosis(1), log_collector(2)]
    result: list[dict] = []
    for ui_step, idx in enumerate([2, 1, 0], start=1):
        if idx < len(node_cps):
            tup = node_cps[idx]
            meta = tup.metadata or {}
            result.append({
                "ui_step": ui_step,
                "checkpoint_id": tup.checkpoint.get("id", ""),
                "data_hash": meta.get("data_hash", ""),
            })
        else:
            result.append({"ui_step": ui_step, "checkpoint_id": "", "data_hash": ""})
    return result


def run_original_diagnosis(raw_logs: str, session_id: str) -> Dict[str, Any]:
    """使用原始 InMemorySaver（无安全校验）执行工作流"""
    graph = get_original_graph()

    initial_state = {
        "messages": [HumanMessage(content=f"请分析以下日志:\n{raw_logs[:200]}...")],
        "raw_logs": raw_logs,
        "session_id": session_id,
        "workflow_status": "pending",
        "log_summary": {},
        "diagnosis_result": {},
        "repair_suggestion": {},
    }
    config = {"configurable": {"thread_id": session_id}}
    with observe_workflow("diagnose", False):
        return graph.invoke(initial_state, config=config)
