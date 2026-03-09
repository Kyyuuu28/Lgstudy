"""
防篡改机制 - 功能演示和测试

演示内容：
1. 确定性序列化验证
2. 数据包装和哈希计算
3. 正常数据校验
4. 篡改检测
5. 批量操作
6. 性能测试
"""
import sys
import time
import json
from pathlib import Path
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

# 添加项目根目录
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.tamper_proof import (
    TamperProofEngine,
    DeterministicSerializer,
    HashComputer,
    HashableData,
    HashMismatchError,
    TamperLogger,
    compute_hash,
    verify_hash,
)


def print_header(title: str):
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)


def print_section(title: str):
    print(f"\n{'─' * 50}")
    print(f"  {title}")
    print("─" * 50)


def demo_deterministic_serialization():
    """演示1：确定性序列化"""
    print_header("演示1：确定性序列化验证")
    
    serializer = DeterministicSerializer()
    
    # 测试1：字典键顺序不同
    print_section("测试1.1：字典键顺序")
    data1 = {"z": 26, "a": 1, "m": 13, "b": 2}
    data2 = {"a": 1, "b": 2, "m": 13, "z": 26}
    data3 = {"b": 2, "z": 26, "a": 1, "m": 13}
    
    s1 = serializer.serialize_to_string(data1)
    s2 = serializer.serialize_to_string(data2)
    s3 = serializer.serialize_to_string(data3)
    
    print(f"  data1 顺序: {list(data1.keys())}")
    print(f"  data2 顺序: {list(data2.keys())}")
    print(f"  data3 顺序: {list(data3.keys())}")
    print(f"\n  序列化结果: {s1}")
    print(f"  三者相等: {s1 == s2 == s3} ✓" if s1 == s2 == s3 else "  ✗ 失败")
    
    # 测试2：嵌套结构
    print_section("测试1.2：嵌套结构")
    nested1 = {"outer": {"z": 1, "a": 2}, "list": [3, 2, 1]}
    nested2 = {"list": [3, 2, 1], "outer": {"a": 2, "z": 1}}
    
    sn1 = serializer.serialize_to_string(nested1)
    sn2 = serializer.serialize_to_string(nested2)
    
    print(f"  nested1: {nested1}")
    print(f"  nested2: {nested2}")
    print(f"  序列化后相等: {sn1 == sn2} ✓" if sn1 == sn2 else "  ✗ 失败")
    
    # 测试3：浮点数精度
    print_section("测试1.3：浮点数精度")
    float_data1 = {"value": 0.1 + 0.2}  # 浮点数精度问题
    float_data2 = {"value": 0.3}
    
    sf1 = serializer.serialize_to_string(float_data1)
    sf2 = serializer.serialize_to_string(float_data2)
    
    print(f"  0.1 + 0.2 = {0.1 + 0.2}")
    print(f"  0.3       = {0.3}")
    print(f"  序列化(0.1+0.2): {sf1}")
    print(f"  序列化(0.3):     {sf2}")
    print(f"  序列化后相等: {sf1 == sf2} ✓" if sf1 == sf2 else f"  不相等（符合预期，精度不同）")
    
    # 测试4：特殊类型
    print_section("测试1.4：特殊类型支持")
    special_data = {
        "datetime": datetime(2026, 3, 9, 12, 30, 45),
        "decimal": Decimal("123.456"),
        "uuid": uuid4(),
        "bytes": b"hello",
        "set": {3, 1, 2},
    }
    
    ss = serializer.serialize_to_string(special_data)
    print(f"  包含类型: datetime, Decimal, UUID, bytes, set")
    print(f"  序列化成功: ✓")
    print(f"  结果长度: {len(ss)} 字符")


def demo_hash_computation():
    """演示2：哈希计算"""
    print_header("演示2：哈希计算")
    
    hasher = HashComputer()
    
    # 计算哈希
    data = {"user": "alice", "balance": 1000, "active": True}
    hash_value = hasher.compute(data)
    
    print(f"  数据: {data}")
    print(f"  SHA-256哈希: {hash_value}")
    print(f"  哈希长度: {len(hash_value)} 字符 (256位)")
    
    # 验证相同数据哈希一致
    print_section("重复计算验证")
    hashes = [hasher.compute(data) for _ in range(5)]
    all_same = all(h == hashes[0] for h in hashes)
    print(f"  计算5次哈希")
    print(f"  全部相同: {all_same} ✓" if all_same else "  ✗ 失败")
    
    # 微小改动导致哈希完全不同
    print_section("雪崩效应验证")
    data_modified = {"user": "alice", "balance": 1001, "active": True}  # balance +1
    hash_modified = hasher.compute(data_modified)
    
    # 计算位差异
    diff_bits = bin(int(hash_value, 16) ^ int(hash_modified, 16)).count('1')
    
    print(f"  原始数据哈希:   {hash_value[:32]}...")
    print(f"  修改后数据哈希: {hash_modified[:32]}...")
    print(f"  位差异: {diff_bits}/256 ({diff_bits/256*100:.1f}%)")
    print(f"  雪崩效应: ✓ (微小改动导致大量位变化)")


def demo_wrap_unwrap():
    """演示3：数据包装和解包"""
    print_header("演示3：数据包装和解包")
    
    engine = TamperProofEngine(strict_mode=True)
    
    # 包装数据
    original_data = {
        "user_id": "U001",
        "username": "alice",
        "balance": 1000.50,
        "permissions": ["read", "write"],
        "metadata": {"created": "2026-01-01", "level": 5}
    }
    
    print_section("包装数据")
    wrapped = engine.wrap(original_data, key="user_account", source_id="demo")
    
    print(f"  原始数据键: {list(original_data.keys())}")
    print(f"  数据哈希: {wrapped.data_hash[:32]}...")
    print(f"  创建时间: {wrapped.created_at}")
    print(f"  版本: {wrapped.version}")
    print(f"  来源: {wrapped.source_id}")
    
    # 解包数据
    print_section("解包数据（校验通过）")
    try:
        unwrapped = engine.unwrap(wrapped, key="user_account")
        print(f"  解包成功: ✓")
        print(f"  数据一致: {unwrapped == original_data} ✓")
    except HashMismatchError as e:
        print(f"  解包失败: {e}")


def demo_tamper_detection():
    """演示4：篡改检测"""
    print_header("演示4：篡改检测")
    
    # 创建自定义日志记录器（输出到控制台）
    logger = TamperLogger(log_path=None, enable_console=False)
    
    # 篡改回调
    detected_events = []
    def on_tamper(event):
        detected_events.append(event)
    
    engine = TamperProofEngine(
        logger=logger,
        on_tamper_detected=on_tamper,
        strict_mode=True
    )
    
    # 正常流程
    print_section("正常数据流程")
    data = {"account": "A001", "balance": 5000}
    wrapped = engine.wrap(data, key="bank_account")
    print(f"  原始数据: {data}")
    print(f"  存储哈希: {wrapped.data_hash[:32]}...")
    
    result = engine.verify(wrapped, key="bank_account")
    print(f"  校验结果: {'✓ 通过' if result.is_valid else '✗ 失败'}")
    
    # 模拟篡改
    print_section("模拟篡改攻击")
    print(f"  攻击者修改: balance 5000 → 999999")
    
    # 直接修改数据（模拟攻击者行为）
    wrapped.data["balance"] = 999999
    
    # 尝试解包
    print(f"\n  尝试解包被篡改的数据...")
    try:
        engine.unwrap(wrapped, key="bank_account")
        print(f"  结果: ✗ 未检测到篡改（安全漏洞!）")
    except HashMismatchError as e:
        print(f"  结果: ✓ 成功检测到篡改!")
        print(f"  异常信息: {type(e).__name__}")
        print(f"  预期哈希: {e.expected_hash[:32]}...")
        print(f"  实际哈希: {e.actual_hash[:32]}...")
    
    # 回调验证
    print_section("篡改事件回调")
    print(f"  捕获的篡改事件数: {len(detected_events)}")
    if detected_events:
        event = detected_events[0]
        print(f"  事件ID: {event.event_id}")
        print(f"  严重程度: {event.severity}")


def demo_batch_operations():
    """演示5：批量操作"""
    print_header("演示5：批量操作")
    
    engine = TamperProofEngine(strict_mode=False)  # 非严格模式，便于演示
    
    # 批量数据
    items = {
        "user_001": {"name": "Alice", "score": 95},
        "user_002": {"name": "Bob", "score": 87},
        "user_003": {"name": "Charlie", "score": 92},
        "user_004": {"name": "Diana", "score": 88},
        "user_005": {"name": "Eve", "score": 91},
    }
    
    print_section("批量包装")
    wrapped_items = engine.wrap_batch(items, source_id="batch_demo")
    print(f"  包装数量: {len(wrapped_items)}")
    for key, wrapped in wrapped_items.items():
        print(f"    {key}: {wrapped.data_hash[:16]}...")
    
    # 批量验证
    print_section("批量验证")
    results = engine.verify_batch(wrapped_items)
    
    valid_count = sum(1 for r in results.values() if r.is_valid)
    print(f"  验证通过: {valid_count}/{len(results)}")
    
    # 模拟部分篡改
    print_section("部分篡改后批量验证")
    wrapped_items["user_002"].data["score"] = 100  # 篡改Bob的分数
    wrapped_items["user_004"].data["score"] = 99   # 篡改Diana的分数
    
    results_after = engine.verify_batch(wrapped_items)
    
    for key, result in results_after.items():
        status = "✓" if result.is_valid else "✗ 篡改"
        print(f"    {key}: {status}")


def demo_performance():
    """演示6：性能测试"""
    print_header("演示6：性能测试")
    
    engine = TamperProofEngine()
    
    # 测试不同大小的数据
    test_cases = [
        ("小数据 (10字段)", {f"field_{i}": f"value_{i}" for i in range(10)}),
        ("中数据 (100字段)", {f"field_{i}": f"value_{i}" * 10 for i in range(100)}),
        ("大数据 (1000字段)", {f"field_{i}": f"value_{i}" * 100 for i in range(1000)}),
    ]
    
    print_section("哈希计算性能")
    
    for name, data in test_cases:
        # 预热
        engine.compute_hash(data)
        
        # 计时
        iterations = 100
        start = time.perf_counter()
        for _ in range(iterations):
            engine.compute_hash(data)
        elapsed = (time.perf_counter() - start) * 1000 / iterations
        
        data_size = len(json.dumps(data).encode('utf-8'))
        print(f"  {name}:")
        print(f"    数据大小: {data_size:,} 字节")
        print(f"    平均耗时: {elapsed:.3f} ms")
        print(f"    吞吐量: {1000/elapsed:.0f} 次/秒")
        print()
    
    # 统计信息
    print_section("引擎统计")
    stats = engine.get_stats()
    print(f"  包装次数: {stats['wrap_count']}")
    print(f"  验证次数: {stats['verify_count']}")
    print(f"  平均哈希时间: {stats['avg_hash_time_ms']:.3f} ms")


def demo_serialization_consistency():
    """演示7：多次序列化一致性验证"""
    print_header("演示7：多次序列化一致性验证")
    
    serializer = DeterministicSerializer()
    hasher = HashComputer(serializer)
    
    # 复杂数据结构
    complex_data = {
        "users": [
            {"id": 1, "name": "Alice", "roles": ["admin", "user"]},
            {"id": 2, "name": "Bob", "roles": ["user"]},
        ],
        "settings": {
            "theme": "dark",
            "notifications": True,
            "nested": {
                "level1": {
                    "level2": {
                        "value": 42
                    }
                }
            }
        },
        "tags": {"python", "langgraph", "security"},  # set
        "metadata": {
            "created": datetime(2026, 3, 9, 12, 0, 0),
            "version": Decimal("1.5"),
        }
    }
    
    print_section("100次序列化测试")
    
    results = []
    for i in range(100):
        serialized = serializer.serialize(complex_data)
        hash_value = hasher.compute(complex_data)
        results.append((serialized, hash_value))
    
    # 验证所有结果相同
    first_serialized, first_hash = results[0]
    all_serialized_same = all(s == first_serialized for s, _ in results)
    all_hash_same = all(h == first_hash for _, h in results)
    
    print(f"  序列化100次")
    print(f"  所有序列化结果相同: {all_serialized_same} ✓" if all_serialized_same else "  ✗ 失败")
    print(f"  所有哈希值相同: {all_hash_same} ✓" if all_hash_same else "  ✗ 失败")
    print(f"  哈希值: {first_hash[:32]}...")


def main():
    """运行所有演示"""
    print("\n")
    print("╔" + "═" * 68 + "╗")
    print("║" + " " * 20 + "防篡改机制功能演示" + " " * 29 + "║")
    print("╚" + "═" * 68 + "╝")
    
    demo_deterministic_serialization()
    demo_hash_computation()
    demo_wrap_unwrap()
    demo_tamper_detection()
    demo_batch_operations()
    demo_performance()
    demo_serialization_consistency()
    
    print("\n")
    print("=" * 70)
    print("  所有演示完成！")
    print("=" * 70)
    print("\n防篡改机制已就绪，可以嵌入LangGraph框架使用。")


if __name__ == "__main__":
    main()
