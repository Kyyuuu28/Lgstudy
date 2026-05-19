"""
适配层 - 安全版 MemorySaver (v2)

继承 LangGraph 原生 InMemorySaver，在 put / get_tuple / list
三个关键路径上注入安全增强逻辑：

  1. 权限控制 (AccessController)
  2. 并发读写锁 (ThreadSafeLockManager)
  3. HMAC 签名 + 链式哈希防篡改
  4. 全链路审计日志
  5. 原子化写入与回滚

设计原则：
  - 对 LangGraph 组件进行 **扩展** 而非 **修改**
  - 所有安全逻辑通过核心层 / 适配层组件完成
  - 兼容 v1 —— 未设置 secret_key 时自动降级为纯 SHA-256
"""
from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from typing import Any, Dict, Optional

from langchain_core.runnables import RunnableConfig

from langgraph.checkpoint.base import (
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from langgraph.checkpoint.memory import InMemorySaver

from src.tamper_proof import TamperProofEngine, HashMismatchError
from src.tamper_proof.serializer import HashComputer
from src.monitoring import (
    observe_checkpoint_operation,
    observe_hash_operation,
    record_tamper_detection,
)
from .access_control import AccessController, Permission
from .concurrency import ThreadSafeLockManager
from .security_utils import SecurityLogger, get_security_logger

logger = logging.getLogger(__name__)


class SafeMemorySaver(InMemorySaver):
    """安全版 MemorySaver v2

    在继承 InMemorySaver 全部功能的基础上提供五项安全增强：
      1. **权限控制** — 每次 put/get/list 前检查 actor 对 thread_id 的权限
      2. **并发锁** — 按 thread_id 粒度读写锁，读可并发、写独占
      3. **HMAC 签名** — 设置 secret_key 后同时存储 HMAC，防止数据+哈希同时被篡改
      4. **链式哈希** — 连接前后 checkpoint 的哈希，防回滚攻击
      5. **原子化写入** — put 失败时回滚，保证数据与哈希的一致性

    向后兼容 v1 用法：

        memory = SafeMemorySaver()  # 即可使用

    全功能用法：

        memory = SafeMemorySaver(
            secret_key="my-hmac-secret",
            access_controller=my_controller,
            strict_mode=True,
        )
    """

    HASH_METADATA_KEY = "data_hash"
    HMAC_METADATA_KEY = "hmac_sig"
    CHAIN_HASH_METADATA_KEY = "chain_hash"
    PREV_CHAIN_HASH_KEY = "prev_chain_hash"

    def __init__(
        self,
        *,
        engine: Optional[TamperProofEngine] = None,
        security_logger: Optional[SecurityLogger] = None,
        strict_mode: bool = True,
        secret_key: Optional[str] = None,
        access_controller: Optional[AccessController] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._engine = engine or TamperProofEngine(strict_mode=strict_mode)
        self._security_logger = security_logger or get_security_logger()
        self._strict_mode = strict_mode
        self._secret_key = secret_key
        self._hmac_hasher: Optional[HashComputer] = (
            HashComputer(secret_key=secret_key) if secret_key else None
        )
        self._access_controller = access_controller or AccessController(enable=False)
        self._lock_manager = ThreadSafeLockManager()
        # thread_id -> 最新 chain_hash（内存缓存）
        self._chain_heads: Dict[str, str] = {}

    # ------------------------------------------------------------------ #
    #  权限检查（内部方法）
    # ------------------------------------------------------------------ #

    def _check_access(
        self,
        config: RunnableConfig,
        permission: Permission,
    ) -> str:
        """检查操作权限，返回 thread_id。

        Raises:
            PermissionError: 权限不足
        """
        thread_id = config["configurable"]["thread_id"]
        actor_id = config.get("configurable", {}).get("actor_id", "system")

        decision = self._access_controller.check_access(actor_id, thread_id, permission)
        if not decision.allowed:
            self._security_logger.log_access_denied(
                thread_id=thread_id,
                actor_id=actor_id,
                reason=decision.reason,
            )
            raise PermissionError(
                f"ACCESS DENIED: actor='{actor_id}' thread='{thread_id}' "
                f"permission={permission.value} reason={decision.reason}"
            )
        return thread_id

    # ------------------------------------------------------------------ #
    #  写入路径：put（原子化 + HMAC + 链式哈希）
    # ------------------------------------------------------------------ #

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        """保存 checkpoint —— 原子化写入 + 安全增强。

        流程：
          1. 权限检查
          2. 计算 SHA-256 哈希
          3. 计算 HMAC 签名（若设置了 secret_key）
          4. 计算链式哈希（连接前序 chain_hash）
          5. 在写锁保护下调用父类 put
          6. 异常时回滚
        """
        with observe_checkpoint_operation("write", True, backend="langgraph"):
            thread_id = self._check_access(config, Permission.WRITE)
            actor_id = config.get("configurable", {}).get("actor_id", "system")
            checkpoint_id = checkpoint.get("id", "")

            channel_values: dict[str, Any] = checkpoint.get("channel_values", {})
            hashable_values = self._extract_hashable(channel_values)

            hash_started_at = time.perf_counter()
            data_hash = self._engine.compute_hash(hashable_values)
            observe_hash_operation("compute_hash", True, time.perf_counter() - hash_started_at)

            if metadata is None:
                metadata = {}
            metadata[self.HASH_METADATA_KEY] = data_hash  # type: ignore[typeddict-unknown-key]

            hmac_sig = ""
            if self._hmac_hasher is not None:
                hmac_started_at = time.perf_counter()
                hmac_sig = self._hmac_hasher.compute_hmac(hashable_values)
                observe_hash_operation("compute_hmac", True, time.perf_counter() - hmac_started_at)
                metadata[self.HMAC_METADATA_KEY] = hmac_sig  # type: ignore[typeddict-unknown-key]

            prev_chain = self._chain_heads.get(thread_id, "")
            chain_started_at = time.perf_counter()
            chain_hash = self._engine._engine_chain_hash(hashable_values, prev_chain) if hasattr(self._engine, '_engine_chain_hash') else ""
            if not chain_hash:
                chain_hash = self._engine.hasher.compute_chain_hash(hashable_values, prev_chain)
            observe_hash_operation("compute_chain_hash", True, time.perf_counter() - chain_started_at)
            metadata[self.CHAIN_HASH_METADATA_KEY] = chain_hash  # type: ignore[typeddict-unknown-key]
            metadata[self.PREV_CHAIN_HASH_KEY] = prev_chain  # type: ignore[typeddict-unknown-key]

            self._security_logger.log_hash_computed(
                thread_id=thread_id,
                checkpoint_id=checkpoint_id,
                data_hash=data_hash,
            )

            with self._lock_manager.write(thread_id):
                old_chain_head = self._chain_heads.get(thread_id)
                try:
                    result_config = super().put(config, checkpoint, metadata, new_versions)
                    self._chain_heads[thread_id] = chain_hash
                except Exception:
                    if old_chain_head is not None:
                        self._chain_heads[thread_id] = old_chain_head
                    else:
                        self._chain_heads.pop(thread_id, None)
                    raise

            self._security_logger.log_checkpoint_write(
                thread_id=thread_id,
                checkpoint_id=checkpoint_id,
                actor_id=actor_id,
                data_hash=data_hash,
                hmac_sig=hmac_sig,
                chain_hash=chain_hash,
            )

            return result_config

    # ------------------------------------------------------------------ #
    #  读取路径：get_tuple
    # ------------------------------------------------------------------ #

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        """读取 checkpoint —— 权限检查 + 读锁 + 完整性校验 + 审计。"""
        with observe_checkpoint_operation("read", True, backend="langgraph"):
            thread_id = self._check_access(config, Permission.READ)
            actor_id = config.get("configurable", {}).get("actor_id", "system")

            with self._lock_manager.read(thread_id):
                result = super().get_tuple(config)

            if result is None:
                return None

            integrity_ok = self._verify_tuple(result, config)

            checkpoint_id = result.checkpoint.get("id", "unknown")
            self._security_logger.log_checkpoint_read(
                thread_id=thread_id,
                checkpoint_id=checkpoint_id,
                actor_id=actor_id,
                integrity_ok=integrity_ok,
            )

            return result

    # ------------------------------------------------------------------ #
    #  遍历路径：list
    # ------------------------------------------------------------------ #

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        """遍历 checkpoint —— 权限检查 + 读锁 + 逐条校验 + 审计。"""
        thread_id = "unknown"
        actor_id = "system"
        if config is not None:
            thread_id = self._check_access(config, Permission.READ)
            actor_id = config.get("configurable", {}).get("actor_id", "system")

        with observe_checkpoint_operation("list", True, backend="langgraph"):
            count = 0
            items: list[CheckpointTuple] = []
            with self._lock_manager.read(thread_id):
                for item in super().list(config, filter=filter, before=before, limit=limit):
                    self._verify_tuple(item, item.config)
                    count += 1
                    items.append(item)

            self._security_logger.log_checkpoint_list(
                thread_id=thread_id,
                actor_id=actor_id,
                count=count,
            )

        for item in items:
            yield item

    # ------------------------------------------------------------------ #
    #  内部方法
    # ------------------------------------------------------------------ #

    def _verify_tuple(
        self,
        tup: CheckpointTuple,
        config: RunnableConfig,
    ) -> bool:
        """验证单个 CheckpointTuple 的完整性。

        校验顺序：SHA-256 哈希 → HMAC 签名 → 链式哈希。
        返回 True 表示通过，False 表示失败（非严格模式下不抛异常）。
        """
        meta = tup.metadata or {}
        stored_hash: str | None = meta.get(self.HASH_METADATA_KEY)  # type: ignore[union-attr]
        if stored_hash is None:
            return True  # 兼容无哈希旧 checkpoint

        channel_values = tup.checkpoint.get("channel_values", {})
        hashable_values = self._extract_hashable(channel_values)
        verify_started_at = time.perf_counter()
        hash_started_at = time.perf_counter()
        computed_hash = self._engine.compute_hash(hashable_values)
        observe_hash_operation("verify_hash", True, time.perf_counter() - hash_started_at)

        thread_id = config["configurable"].get("thread_id", "unknown")
        checkpoint_id = tup.checkpoint.get("id", "unknown")

        # 1. SHA-256 校验
        if computed_hash != stored_hash:
            record_tamper_detection("checkpoint_hash", True, True, time.perf_counter() - verify_started_at)
            self._security_logger.log_tamper_detected(
                thread_id=thread_id,
                checkpoint_id=checkpoint_id,
                expected_hash=stored_hash,
                actual_hash=computed_hash,
            )
            if self._strict_mode:
                raise HashMismatchError(
                    data_key=f"checkpoint:{checkpoint_id}",
                    expected_hash=stored_hash,
                    actual_hash=computed_hash,
                    context={"thread_id": thread_id, "checkpoint_id": checkpoint_id},
                )
            return False

        # 2. HMAC 校验（仅在设置了 secret_key 时）
        stored_hmac: str | None = meta.get(self.HMAC_METADATA_KEY)  # type: ignore[union-attr]
        if stored_hmac and self._hmac_hasher is not None:
            hmac_started_at = time.perf_counter()
            hmac_ok = self._hmac_hasher.verify_hmac(hashable_values, stored_hmac)
            observe_hash_operation("verify_hmac", True, time.perf_counter() - hmac_started_at)
            if not hmac_ok:
                record_tamper_detection("hmac_signature", True, True, time.perf_counter() - verify_started_at)
                self._security_logger.log_tamper_detected(
                    thread_id=thread_id,
                    checkpoint_id=checkpoint_id,
                    expected_hash=f"hmac:{stored_hmac[:16]}",
                    actual_hash="hmac:MISMATCH",
                    extra_context={"type": "hmac_verification_failed"},
                )
                if self._strict_mode:
                    raise HashMismatchError(
                        data_key=f"checkpoint:{checkpoint_id}:hmac",
                        expected_hash=stored_hmac,
                        actual_hash="HMAC_MISMATCH",
                        context={"thread_id": thread_id, "type": "hmac"},
                    )
                return False

        # 3. 链式哈希校验
        stored_chain: str | None = meta.get(self.CHAIN_HASH_METADATA_KEY)  # type: ignore[union-attr]
        stored_prev: str | None = meta.get(self.PREV_CHAIN_HASH_KEY)  # type: ignore[union-attr]
        if stored_chain and stored_prev is not None:
            chain_started_at = time.perf_counter()
            computed_chain = self._engine.hasher.compute_chain_hash(
                hashable_values, stored_prev
            )
            observe_hash_operation("verify_chain_hash", True, time.perf_counter() - chain_started_at)
            if computed_chain != stored_chain:
                record_tamper_detection("chain_hash", True, True, time.perf_counter() - verify_started_at)
                self._security_logger.log_tamper_detected(
                    thread_id=thread_id,
                    checkpoint_id=checkpoint_id,
                    expected_hash=f"chain:{stored_chain[:16]}",
                    actual_hash=f"chain:{computed_chain[:16]}",
                    extra_context={"type": "chain_hash_failed"},
                )
                if self._strict_mode:
                    raise HashMismatchError(
                        data_key=f"checkpoint:{checkpoint_id}:chain",
                        expected_hash=stored_chain,
                        actual_hash=computed_chain,
                        context={"thread_id": thread_id, "type": "chain_hash"},
                    )
                return False

        # 全部通过
                record_tamper_detection("checkpoint_hash", True, False, time.perf_counter() - verify_started_at)
        self._security_logger.log_hash_verified(
            thread_id=thread_id,
            checkpoint_id=checkpoint_id,
        )
        return True

    @staticmethod
    def _extract_hashable(channel_values: dict[str, Any]) -> dict[str, Any]:
        """从 channel_values 中提取可序列化的数据用于哈希计算。"""
        result: dict[str, Any] = {}
        for key, value in channel_values.items():
            try:
                if isinstance(value, (str, int, float, bool, type(None))):
                    result[key] = value
                elif isinstance(value, (list, tuple)):
                    result[key] = [_safe_repr(item) for item in value]
                elif isinstance(value, dict):
                    result[key] = {k: _safe_repr(v) for k, v in value.items()}
                else:
                    result[key] = _safe_repr(value)
            except Exception:
                result[key] = str(value)
        return result


def _safe_repr(obj: Any) -> Any:
    """将对象转为可确定性序列化的表示。"""
    if isinstance(obj, (str, int, float, bool, type(None))):
        return obj
    if isinstance(obj, dict):
        return {k: _safe_repr(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_safe_repr(item) for item in obj]
    if hasattr(obj, "model_dump"):
        try:
            return obj.model_dump()
        except Exception:
            pass
    if hasattr(obj, "dict"):
        try:
            return obj.dict()
        except Exception:
            pass
    return repr(obj)
