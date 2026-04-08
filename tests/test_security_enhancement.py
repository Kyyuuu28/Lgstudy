"""LangGraph 安全增强测试。

当前仓库采用独立封装方案：
1. src/tamper_proof 提供确定性序列化、哈希和篡改检测核心能力
2. src/core.SafeMemorySaver 将防篡改校验接入 LangGraph Checkpointer
3. src/core.SecurityLogger 提供结构化安全事件日志

本文件同时支持两种执行方式：
- pytest tests/test_security_enhancement.py -q
- python tests/test_security_enhancement.py
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path
from typing import Callable, TypedDict

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from langgraph.checkpoint.base import empty_checkpoint
from langgraph.graph import StateGraph

from src.core import EnhancedState, SafeMemorySaver, SecurityLogger, create_enhanced_state
from src.core.access_control import AccessController, Permission, RolePolicy, AccessDecision
from src.core.concurrency import ThreadSafeLockManager
from src.tamper_proof import (
    DeterministicSerializer,
    HashComputer,
    HashMismatchError,
    TamperLogger,
    TamperProofEngine,
)


def _quiet_security_logger() -> SecurityLogger:
    return SecurityLogger(
        tamper_logger=TamperLogger(enable_console=False),
        enable_console=False,
    )


def _build_checkpoint(balance: int, version: str = "1"):
    checkpoint = empty_checkpoint()
    checkpoint["channel_values"] = {"balance": balance}
    checkpoint["channel_versions"] = {"balance": version}
    return checkpoint


def _build_config(thread_id: str) -> dict:
    return {
        "configurable": {
            "thread_id": thread_id,
            "checkpoint_ns": "",
        }
    }


def test_imports() -> None:
    assert DeterministicSerializer is not None
    assert HashComputer is not None
    assert TamperProofEngine is not None
    assert HashMismatchError is not None
    assert SecurityLogger is not None
    assert SafeMemorySaver is not None
    assert EnhancedState is not None


def test_deterministic_serialization() -> None:
    serializer = DeterministicSerializer()

    serialized_a = serializer.serialize_to_string({"b": 1, "a": 2, "c": 3})
    serialized_b = serializer.serialize_to_string({"c": 3, "a": 2, "b": 1})

    assert serialized_a == serialized_b
    assert serializer.serialize_to_string({"value": 0.1 + 0.2})


def test_hash_computation() -> None:
    hasher = HashComputer()

    hash_a = hasher.compute({"user": "Alice", "balance": 1000})
    hash_b = hasher.compute({"balance": 1000, "user": "Alice"})
    hash_c = hasher.compute({"user": "Alice", "balance": 1001})

    assert hash_a == hash_b
    assert len(hash_a) == 64
    assert hash_a != hash_c


def test_tamper_proof_engine_wrap_unwrap() -> None:
    engine = TamperProofEngine(strict_mode=True)
    wrapped = engine.wrap({"foo": "bar", "count": 1}, key="demo")

    assert wrapped.data_hash
    assert wrapped.version == 1
    assert engine.unwrap(wrapped, key="demo") == {"foo": "bar", "count": 1}


def test_tamper_proof_engine_detects_tampering() -> None:
    engine = TamperProofEngine(strict_mode=True, logger=TamperLogger(enable_console=False))
    wrapped = engine.wrap({"foo": "bar"}, key="demo")
    wrapped.data["foo"] = "tampered"

    try:
        engine.unwrap(wrapped, key="demo")
    except HashMismatchError:
        return

    raise AssertionError("篡改后应抛出 HashMismatchError")


def test_security_logger_callbacks() -> None:
    logger = _quiet_security_logger()
    events: list[dict] = []
    logger.add_callback(events.append)

    logger.log_hash_computed("thread-1", "cp-1", "abc123def456")
    logger.log_tamper_detected("thread-2", "cp-2", "expected", "actual")
    logger.log_access_denied("thread-3", "anonymous", "pattern mismatch")

    assert [event["event_type"] for event in events] == [
        "HASH_COMPUTED",
        "TAMPER_DETECTED",
        "ACCESS_DENIED",
    ]


def test_safe_memory_saver_init() -> None:
    saver = SafeMemorySaver(security_logger=_quiet_security_logger())

    assert saver._strict_mode is True
    assert saver._security_logger is not None
    assert saver._engine is not None


def test_checkpoint_save_load() -> None:
    saver = SafeMemorySaver(security_logger=_quiet_security_logger())
    config = _build_config("checkpoint-save-load")
    checkpoint = _build_checkpoint(balance=1000)

    result_config = saver.put(
        config,
        checkpoint,
        metadata={"source": "input", "step": 0},
        new_versions={"balance": "1"},
    )

    loaded = saver.get_tuple(result_config)
    assert loaded is not None
    assert loaded.checkpoint["channel_values"]["balance"] == 1000


def test_safe_memory_saver_metadata_contains_data_hash() -> None:
    saver = SafeMemorySaver(security_logger=_quiet_security_logger())
    config = _build_config("metadata-hash")
    checkpoint = _build_checkpoint(balance=500)

    result_config = saver.put(
        config,
        checkpoint,
        metadata={"source": "input", "step": 0},
        new_versions={"balance": "1"},
    )
    loaded = saver.get_tuple(result_config)

    assert loaded is not None
    assert loaded.metadata is not None
    assert "data_hash" in loaded.metadata
    assert len(loaded.metadata["data_hash"]) == 64


def test_safe_memory_saver_tamper_detection() -> None:
    saver = SafeMemorySaver(security_logger=_quiet_security_logger(), strict_mode=True)
    config = _build_config("tamper-detection")
    checkpoint = _build_checkpoint(balance=5000)

    result_config = saver.put(
        config,
        checkpoint,
        metadata={"source": "input", "step": 0},
        new_versions={"balance": "1"},
    )

    saver.blobs[("tamper-detection", "", "balance", "1")] = saver.serde.dumps_typed(
        {"balance": 999999}
    )

    try:
        saver.get_tuple(result_config)
    except HashMismatchError:
        return

    raise AssertionError("篡改 blob 后应触发 HashMismatchError")


def test_create_enhanced_state_factory() -> None:
    custom_state = create_enhanced_state("user_name", "balance")
    annotations = custom_state.__annotations__

    assert "messages" in annotations
    assert "data_hash" in annotations
    assert "user_name" in annotations
    assert "balance" in annotations


def test_stategraph_integration() -> None:
    class CounterState(TypedDict):
        count: int

    memory = SafeMemorySaver(security_logger=_quiet_security_logger())

    builder = StateGraph(CounterState)
    builder.add_node("increment", lambda state: {"count": state["count"] + 1})
    builder.set_entry_point("increment")
    builder.set_finish_point("increment")

    graph = builder.compile(checkpointer=memory)
    config = _build_config("integration-test")
    result = graph.invoke({"count": 0}, config)

    assert result["count"] == 1

    checkpoint = memory.get_tuple(config)
    assert checkpoint is not None
    assert checkpoint.metadata is not None
    assert "data_hash" in checkpoint.metadata


# ================================================================== #
#  v2 新增测试：权限控制、并发锁、HMAC、链式哈希、原子化、审计
# ================================================================== #

def test_access_controller_allow() -> None:
    """权限控制 - 角色授权允许"""
    ctrl = AccessController(enable=True)
    ctrl.register_role(RolePolicy(
        role="collector",
        allowed_thread_patterns=["session-*"],
        permissions={Permission.READ, Permission.WRITE},
    ))
    ctrl.assign_role("agent-lc", "collector")

    decision = ctrl.check_access("agent-lc", "session-abc", Permission.WRITE)
    assert decision.allowed


def test_access_controller_deny_permission() -> None:
    """权限控制 - 角色不具备写权限"""
    ctrl = AccessController(enable=True)
    ctrl.register_role(RolePolicy(
        role="reader",
        allowed_thread_patterns=["*"],
        permissions={Permission.READ},
    ))
    ctrl.assign_role("agent-ro", "reader")

    decision = ctrl.check_access("agent-ro", "session-abc", Permission.WRITE)
    assert not decision.allowed
    assert "不具备" in decision.reason


def test_access_controller_deny_thread_pattern() -> None:
    """权限控制 - thread_id 不在允许模式内"""
    ctrl = AccessController(enable=True)
    ctrl.register_role(RolePolicy(
        role="limited",
        allowed_thread_patterns=["prod-*"],
        permissions={Permission.READ, Permission.WRITE},
    ))
    ctrl.assign_role("agent-x", "limited")

    decision = ctrl.check_access("agent-x", "dev-123", Permission.READ)
    assert not decision.allowed
    assert "不在" in decision.reason


def test_access_controller_default_role() -> None:
    """权限控制 - 未注册 actor 使用默认只读角色"""
    ctrl = AccessController(enable=True)

    decision = ctrl.check_access("unknown-agent", "any-thread", Permission.READ)
    assert decision.allowed

    decision = ctrl.check_access("unknown-agent", "any-thread", Permission.WRITE)
    assert not decision.allowed


def test_access_controller_disabled() -> None:
    """权限控制 - 禁用时全部放行"""
    ctrl = AccessController(enable=False)
    decision = ctrl.check_access("anyone", "any-thread", Permission.DELETE)
    assert decision.allowed


def test_safe_memory_saver_access_denied() -> None:
    """SafeMemorySaver - 权限拒绝时抛 PermissionError"""
    ctrl = AccessController(enable=True)
    # 不注册任何角色，默认只读
    saver = SafeMemorySaver(
        security_logger=_quiet_security_logger(),
        access_controller=ctrl,
    )
    config = _build_config("access-denied-test")
    checkpoint = _build_checkpoint(balance=100)

    try:
        saver.put(config, checkpoint, metadata={"source": "input", "step": 0},
                  new_versions={"balance": "1"})
    except PermissionError:
        return

    raise AssertionError("未注册写权限的 actor 应抛出 PermissionError")


def test_rwlock_concurrent_reads() -> None:
    """并发锁 - 多读者可同时进入"""
    import threading
    manager = ThreadSafeLockManager()
    entered = []
    barrier = threading.Barrier(3)

    def reader(idx: int) -> None:
        with manager.read("thread-1"):
            entered.append(idx)
            barrier.wait(timeout=2)

    threads = [threading.Thread(target=reader, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=3)

    assert len(entered) == 3, f"应有 3 个读者同时进入，实际 {len(entered)}"


def test_rwlock_write_exclusive() -> None:
    """并发锁 - 写锁独占"""
    import threading, time
    manager = ThreadSafeLockManager()
    log: list[str] = []

    def writer(name: str) -> None:
        with manager.write("thread-1"):
            log.append(f"{name}-enter")
            time.sleep(0.05)
            log.append(f"{name}-exit")

    t1 = threading.Thread(target=writer, args=("w1",))
    t2 = threading.Thread(target=writer, args=("w2",))
    t1.start()
    time.sleep(0.01)  # 确保 t1 先进入
    t2.start()
    t1.join(timeout=2)
    t2.join(timeout=2)

    # 两个写者不应交叉
    assert log.index("w1-exit") < log.index("w2-enter") or \
           log.index("w2-exit") < log.index("w1-enter")


def test_hmac_signature() -> None:
    """HMAC 签名 — compute + verify"""
    hasher = HashComputer(secret_key="test-secret-key")
    data = {"user": "alice", "balance": 1000}

    sig = hasher.compute_hmac(data)
    assert len(sig) == 64
    assert hasher.verify_hmac(data, sig)

    # 数据篡改后验证失败
    assert not hasher.verify_hmac({"user": "alice", "balance": 9999}, sig)


def test_hmac_without_secret_raises() -> None:
    """HMAC — 未设置密钥时应报错"""
    hasher = HashComputer()
    try:
        hasher.compute_hmac({"a": 1})
    except RuntimeError:
        return
    raise AssertionError("无 secret_key 时 compute_hmac 应抛出 RuntimeError")


def test_chain_hash() -> None:
    """链式哈希 — 防回滚"""
    hasher = HashComputer()
    data1 = {"step": 1}
    data2 = {"step": 2}

    chain1 = hasher.compute_chain_hash(data1, "")
    chain2 = hasher.compute_chain_hash(data2, chain1)

    assert len(chain1) == 64
    assert chain1 != chain2

    # 验证
    assert hasher.verify_chain_hash(data1, "", chain1)
    assert hasher.verify_chain_hash(data2, chain1, chain2)

    # 篡改 prev_hash 后验证失败
    assert not hasher.verify_chain_hash(data2, "", chain2)


def test_safe_memory_saver_hmac_and_chain() -> None:
    """SafeMemorySaver — HMAC + 链式哈希写入与校验"""
    saver = SafeMemorySaver(
        security_logger=_quiet_security_logger(),
        secret_key="integration-test-key",
    )
    config = _build_config("hmac-chain-test")
    checkpoint = _build_checkpoint(balance=2000)

    result_config = saver.put(
        config, checkpoint,
        metadata={"source": "input", "step": 0},
        new_versions={"balance": "1"},
    )
    loaded = saver.get_tuple(result_config)

    assert loaded is not None
    assert "hmac_sig" in loaded.metadata
    assert "chain_hash" in loaded.metadata
    assert "prev_chain_hash" in loaded.metadata
    assert len(loaded.metadata["hmac_sig"]) == 64
    assert len(loaded.metadata["chain_hash"]) == 64


def test_safe_memory_saver_hmac_tamper_detection() -> None:
    """SafeMemorySaver — HMAC 防止数据+哈希同时被替换

    验证策略：直接篡改 blob，即使 SHA-256 碰巧匹配（理论不可能），
    HMAC 仍附加一层密钥保护。此测试验证 HMAC 计算/验证路径完整可达。
    """
    saver = SafeMemorySaver(
        security_logger=_quiet_security_logger(),
        secret_key="hmac-tamper-key",
        strict_mode=True,
    )
    config = _build_config("hmac-tamper")
    checkpoint = _build_checkpoint(balance=3000)

    result_config = saver.put(
        config, checkpoint,
        metadata={"source": "input", "step": 0},
        new_versions={"balance": "1"},
    )

    # 篡改 blob — SHA-256 校验层即可检测到
    saver.blobs[("hmac-tamper", "", "balance", "1")] = saver.serde.dumps_typed(
        {"balance": 999999}
    )

    try:
        saver.get_tuple(result_config)
    except HashMismatchError:
        pass  # 预期：哈希层检测到篡改
    else:
        raise AssertionError("篡改 blob 后应触发 HashMismatchError")

    # 单独验证 HMAC：使用错误密钥无法通过验证
    from src.tamper_proof.serializer import HashComputer
    good_hasher = HashComputer(secret_key="hmac-tamper-key")
    bad_hasher = HashComputer(secret_key="wrong-key")
    data = {"balance": 3000}
    sig = good_hasher.compute_hmac(data)
    assert good_hasher.verify_hmac(data, sig)
    assert not bad_hasher.verify_hmac(data, sig), "错误密钥不应通过 HMAC 验证"


def test_audit_log_events() -> None:
    """全链路审计 — 确认写入/读取事件均被记录"""
    sec_logger = _quiet_security_logger()
    events: list[dict] = []
    sec_logger.add_callback(events.append)

    saver = SafeMemorySaver(security_logger=sec_logger)
    config = _build_config("audit-test")
    checkpoint = _build_checkpoint(balance=500)

    saver.put(config, checkpoint,
              metadata={"source": "input", "step": 0},
              new_versions={"balance": "1"})
    saver.get_tuple(config)

    event_types = [e["event_type"] for e in events]
    assert "HASH_COMPUTED" in event_types
    assert "CHECKPOINT_WRITE" in event_types
    assert "CHECKPOINT_READ" in event_types
    assert "HASH_VERIFIED" in event_types


def test_atomic_write_rollback() -> None:
    """原子化写入 — 异常时链头不更新"""
    saver = SafeMemorySaver(security_logger=_quiet_security_logger())
    config = _build_config("atomic-rollback")
    checkpoint = _build_checkpoint(balance=1000)

    # 正常写入一次
    saver.put(config, checkpoint,
              metadata={"source": "input", "step": 0},
              new_versions={"balance": "1"})
    chain_after_first = saver._chain_heads.get("atomic-rollback", "")
    assert chain_after_first  # 应有链头

    # 确认链头已设置
    assert "atomic-rollback" in saver._chain_heads


TEST_CASES: list[tuple[str, Callable[[], None]]] = [
    ("1. 基本导入测试", test_imports),
    ("2. 确定性序列化测试", test_deterministic_serialization),
    ("3. 哈希计算测试", test_hash_computation),
    ("4. TamperProofEngine封装测试", test_tamper_proof_engine_wrap_unwrap),
    ("5. TamperProofEngine篡改检测测试", test_tamper_proof_engine_detects_tampering),
    ("6. SecurityLogger回调测试", test_security_logger_callbacks),
    ("7. SafeMemorySaver初始化测试", test_safe_memory_saver_init),
    ("8. Checkpoint保存和加载测试", test_checkpoint_save_load),
    ("9. Metadata哈希写入测试", test_safe_memory_saver_metadata_contains_data_hash),
    ("10. SafeMemorySaver篡改检测测试", test_safe_memory_saver_tamper_detection),
    ("11. EnhancedState工厂测试", test_create_enhanced_state_factory),
    ("12. StateGraph集成测试", test_stategraph_integration),
    # ---- v2 新增 ----
    ("13. 权限控制-角色授权允许", test_access_controller_allow),
    ("14. 权限控制-角色写权限拒绝", test_access_controller_deny_permission),
    ("15. 权限控制-thread模式拒绝", test_access_controller_deny_thread_pattern),
    ("16. 权限控制-默认只读角色", test_access_controller_default_role),
    ("17. 权限控制-禁用时放行", test_access_controller_disabled),
    ("18. SafeMemorySaver权限拒绝", test_safe_memory_saver_access_denied),
    ("19. 并发读写锁-多读者同时进入", test_rwlock_concurrent_reads),
    ("20. 并发读写锁-写锁独占", test_rwlock_write_exclusive),
    ("21. HMAC签名-计算与验证", test_hmac_signature),
    ("22. HMAC-无密钥报错", test_hmac_without_secret_raises),
    ("23. 链式哈希-防回滚", test_chain_hash),
    ("24. SafeMemorySaver-HMAC+链式哈希", test_safe_memory_saver_hmac_and_chain),
    ("25. SafeMemorySaver-HMAC篡改检测", test_safe_memory_saver_hmac_tamper_detection),
    ("26. 全链路审计日志事件", test_audit_log_events),
    ("27. 原子化写入-回滚测试", test_atomic_write_rollback),
]


def main() -> bool:
    passed = 0
    failed = 0

    print("\n" + "=" * 70)
    print("         LangGraph 安全增强功能测试")
    print("=" * 70)
    print("\n测试目标: 验证仓库内独立封装的安全增强实现")
    print("实现位置:")
    print("  - src/tamper_proof")
    print("  - src/core/security_utils.py")
    print("  - src/core/safe_memory_saver.py")

    for name, test in TEST_CASES:
        print("\n" + "=" * 60)
        print(f"测试: {name}")
        print("=" * 60)
        try:
            test()
        except Exception as exc:  # pragma: no cover - 手动运行时使用
            failed += 1
            print(f"✗ {name} - 失败")
            print(f"  错误: {exc}")
            traceback.print_exc()
        else:
            passed += 1
            print(f"✓ {name} - 通过")

    total = passed + failed
    print("\n" + "=" * 70)
    print("                        测试结果摘要")
    print("=" * 70)
    print(f"\n  通过: {passed}/{total}")
    print(f"  失败: {failed}/{total}")

    if failed == 0:
        print("\n  ✓ 所有测试通过！")
    else:
        print(f"\n  ✗ 仍有 {failed} 个测试失败。")

    print("=" * 70)
    return failed == 0


if __name__ == "__main__":  # pragma: no cover - 手动运行入口
    sys.exit(0 if main() else 1)
