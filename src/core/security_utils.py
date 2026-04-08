"""
适配层 - 安全工具集

提供面向 LangGraph checkpoint 场景的安全日志记录能力，
底层调用核心层 TamperLogger 实现日志输出。

v2: 增加全链路审计日志（读/写/删除均记录），携带 actor_id。
"""
import logging
from collections.abc import Callable
from typing import Any, Dict, Optional

from src.tamper_proof.logger import TamperLogger, get_default_logger as _get_tamper_logger

logger = logging.getLogger(__name__)


class SecurityLogger:
    """LangGraph Checkpoint 安全日志记录器

    对核心层 TamperLogger 进行封装，提供
    checkpoint 写入 / 读取 / 篡改检测 三类语义化日志接口。

    Example:
        >>> sec_logger = SecurityLogger()
        >>> sec_logger.log_hash_computed("thread-1", "cp-001", "abc123...")
        >>> sec_logger.log_tamper_detected("thread-1", "cp-001", "abc...", "def...")
    """

    def __init__(
        self,
        tamper_logger: Optional[TamperLogger] = None,
        enable_console: bool = True,
        callbacks: Optional[list[Callable[[Dict[str, Any]], None]]] = None,
    ) -> None:
        self._tamper_logger = tamper_logger or _get_tamper_logger()
        self._std_logger = logging.getLogger("security_utils")
        self._callbacks = list(callbacks or [])
        self._std_logger.propagate = False
        if not self._std_logger.handlers:
            if enable_console:
                handler = logging.StreamHandler()
                handler.setLevel(logging.INFO)
                formatter = logging.Formatter(
                    "[%(asctime)s] %(name)s - %(levelname)s - %(message)s"
                )
                handler.setFormatter(formatter)
                self._std_logger.addHandler(handler)
                self._std_logger.setLevel(logging.INFO)
            else:
                self._std_logger.addHandler(logging.NullHandler())

    def add_callback(self, callback: Callable[[Dict[str, Any]], None]) -> None:
        """注册安全事件回调。"""
        self._callbacks.append(callback)

    def _emit_event(self, event_type: str, **event: Any) -> None:
        """向已注册回调分发结构化安全事件。"""
        payload = {"event_type": event_type, **event}
        for callback in list(self._callbacks):
            try:
                callback(payload)
            except Exception as exc:
                self._std_logger.error("安全事件回调执行失败: %s", exc)

    # ------------------------------------------------------------------ #
    #  写入阶段日志
    # ------------------------------------------------------------------ #

    def log_hash_computed(
        self,
        thread_id: str,
        checkpoint_id: str,
        data_hash: str,
    ) -> None:
        """记录哈希计算事件（checkpoint 写入时调用）。"""
        self._std_logger.info(
            "哈希已计算 | thread=%s | checkpoint=%s | hash=%s...%s",
            thread_id,
            checkpoint_id,
            data_hash[:8],
            data_hash[-4:],
        )
        self._emit_event(
            "HASH_COMPUTED",
            thread_id=thread_id,
            checkpoint_id=checkpoint_id,
            data_hash=data_hash,
        )

    # ------------------------------------------------------------------ #
    #  读取阶段日志
    # ------------------------------------------------------------------ #

    def log_hash_verified(
        self,
        thread_id: str,
        checkpoint_id: str,
    ) -> None:
        """记录哈希校验通过事件（checkpoint 读取时调用）。"""
        self._std_logger.info(
            "完整性校验通过 | thread=%s | checkpoint=%s",
            thread_id,
            checkpoint_id,
        )
        self._emit_event(
            "HASH_VERIFIED",
            thread_id=thread_id,
            checkpoint_id=checkpoint_id,
        )

    def log_access_denied(
        self,
        thread_id: str,
        actor_id: str,
        reason: str,
        extra_context: Optional[Dict[str, Any]] = None,
    ) -> None:
        """记录访问拒绝事件。"""
        context: Dict[str, Any] = {
            "thread_id": thread_id,
            "actor_id": actor_id,
            "reason": reason,
            **(extra_context or {}),
        }

        self._std_logger.warning(
            "访问被拒绝 | thread=%s | actor=%s | reason=%s",
            thread_id,
            actor_id,
            reason,
        )
        self._emit_event("ACCESS_DENIED", **context)

    # ------------------------------------------------------------------ #
    #  篡改检测日志
    # ------------------------------------------------------------------ #

    def log_tamper_detected(
        self,
        thread_id: str,
        checkpoint_id: str,
        expected_hash: str,
        actual_hash: str,
        extra_context: Optional[Dict[str, Any]] = None,
    ) -> None:
        """记录篡改检测事件（哈希不匹配时调用）。

        同时写入：
          1. 标准日志（CRITICAL 级别）
          2. 核心层 TamperLogger（JSONL 文件 + 回调）
        """
        context: Dict[str, Any] = {
            "thread_id": thread_id,
            "checkpoint_id": checkpoint_id,
            **(extra_context or {}),
        }

        # 标准日志
        self._std_logger.critical(
            "篡改检测! | thread=%s | checkpoint=%s | expected=%s... | actual=%s...",
            thread_id,
            checkpoint_id,
            expected_hash[:16],
            actual_hash[:16],
        )
        self._emit_event(
            "TAMPER_DETECTED",
            **context,
            expected_hash=expected_hash,
            actual_hash=actual_hash,
        )

        # 核心层日志（写 JSONL + 回调）
        self._tamper_logger.log_tampering(
            data_key=f"checkpoint:{checkpoint_id}",
            expected_hash=expected_hash,
            actual_hash=actual_hash,
            severity="critical",
            context=context,
        )

    # ------------------------------------------------------------------ #
    #  全链路审计日志 (v2 新增)
    # ------------------------------------------------------------------ #

    def log_checkpoint_write(
        self,
        thread_id: str,
        checkpoint_id: str,
        actor_id: str = "system",
        data_hash: str = "",
        hmac_sig: str = "",
        chain_hash: str = "",
    ) -> None:
        """记录 checkpoint 写入事件（含操作者）。"""
        self._std_logger.info(
            "Checkpoint 写入 | thread=%s | checkpoint=%s | actor=%s | hash=%s…",
            thread_id, checkpoint_id, actor_id, data_hash[:8] if data_hash else "N/A",
        )
        self._emit_event(
            "CHECKPOINT_WRITE",
            thread_id=thread_id,
            checkpoint_id=checkpoint_id,
            actor_id=actor_id,
            data_hash=data_hash,
            hmac_sig=hmac_sig[:16] if hmac_sig else "",
            chain_hash=chain_hash[:16] if chain_hash else "",
        )

    def log_checkpoint_read(
        self,
        thread_id: str,
        checkpoint_id: str,
        actor_id: str = "system",
        integrity_ok: bool = True,
    ) -> None:
        """记录 checkpoint 读取事件（含操作者 + 完整性结果）。"""
        level = logging.INFO if integrity_ok else logging.WARNING
        self._std_logger.log(
            level,
            "Checkpoint 读取 | thread=%s | checkpoint=%s | actor=%s | integrity=%s",
            thread_id, checkpoint_id, actor_id, "OK" if integrity_ok else "FAIL",
        )
        self._emit_event(
            "CHECKPOINT_READ",
            thread_id=thread_id,
            checkpoint_id=checkpoint_id,
            actor_id=actor_id,
            integrity_ok=integrity_ok,
        )

    def log_checkpoint_list(
        self,
        thread_id: str,
        actor_id: str = "system",
        count: int = 0,
    ) -> None:
        """记录 checkpoint 遍历事件。"""
        self._std_logger.info(
            "Checkpoint 遍历 | thread=%s | actor=%s | count=%d",
            thread_id, actor_id, count,
        )
        self._emit_event(
            "CHECKPOINT_LIST",
            thread_id=thread_id,
            actor_id=actor_id,
            count=count,
        )


# ------------------------------------------------------------------ #
#  模块级单例
# ------------------------------------------------------------------ #

_security_logger: Optional[SecurityLogger] = None


def get_security_logger() -> SecurityLogger:
    """获取全局 SecurityLogger 单例。"""
    global _security_logger
    if _security_logger is None:
        _security_logger = SecurityLogger()
    return _security_logger


def set_security_logger(sec_logger: SecurityLogger) -> None:
    """替换全局 SecurityLogger 单例。"""
    global _security_logger
    _security_logger = sec_logger
