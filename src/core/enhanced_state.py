"""
适配层 - 增强版 State 数据结构

在 LangGraph State 基础上增加 data_hash 字段，
使防篡改哈希值能够随 State 在图节点间流转。

设计原则：扩展而非修改 LangGraph 原生类型。
"""
from typing import TypedDict, Annotated, Any, Dict, List, Optional
from operator import add
from langgraph.graph import MessagesState


class EnhancedState(TypedDict):
    """增强版 State —— 在标准 LangGraph State 上附加哈希校验字段

    字段说明:
        messages:  对话消息列表（LangGraph 标准字段，使用 add reducer 追加）
        data_hash: 当前 State 数据的 SHA-256 哈希值，由 SafeMemorySaver 自动维护
    """
    messages: Annotated[list, add]
    data_hash: str


class EnhancedMessagesState(MessagesState):
    """基于 LangGraph MessagesState 的增强版本

    继承 MessagesState 的全部功能（内置 messages reducer），
    额外增加 data_hash 字段用于防篡改校验。
    """
    data_hash: str


def create_enhanced_state(*extra_fields: str) -> type:
    """工厂函数 —— 动态创建带有 data_hash 的自定义 State

    当应用层需要在 State 中携带业务字段时，使用此函数：

        MyState = create_enhanced_state("user_name", "balance")

    等价于手动定义:

        class MyState(TypedDict):
            messages: Annotated[list, add]
            data_hash: str
            user_name: Any
            balance: Any

    Args:
        *extra_fields: 需要额外添加的字段名

    Returns:
        一个新的 TypedDict 类型
    """
    annotations: Dict[str, Any] = {
        "messages": Annotated[list, add],
        "data_hash": str,
    }
    for field_name in extra_fields:
        annotations[field_name] = Any

    # 使用 TypedDict 函数形式动态创建
    state_cls = TypedDict("CustomEnhancedState", annotations)  # type: ignore[call-overload]
    return state_cls
