"""
端到端数据流测试

验证完整数据流:
  JSON 文件 → 导入脚本 → MySQL（持久化）→ Redis（缓存）→ Agent / UI

测试内容:
  1. Redis 缓存命中
  2. file_store API 读写（走 SyncStorageBackend）
  3. 缓存失效后自动回源 MySQL
  4. Agent 运行流程（使用新存储层）
  5. API 接口兼容性
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import redis

PASS = 0
FAIL = 0


def check(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ✅ {name}")
    else:
        FAIL += 1
        print(f"  ❌ {name} — {detail}")


# ================================================================
print("=" * 60)
print("测试 1: Redis 连接与缓存数据")
print("=" * 60)

r = redis.Redis(host="localhost", port=6379, db=0, decode_responses=True)
check("Redis PING", r.ping())

ops_keys = r.keys("langgraph:ops:*")
check("Redis 缓存键数量 >= 28", len(ops_keys) >= 28, f"实际: {len(ops_keys)}")

# 检查各类型缓存都存在
session_keys = [k for k in ops_keys if ":session:" in k]
logs_keys = [k for k in ops_keys if ":logs:" in k]
diag_keys = [k for k in ops_keys if ":diagnosis:" in k]
repair_keys = [k for k in ops_keys if ":repair:" in k]
check("session 缓存 7 条", len(session_keys) == 7, f"实际: {len(session_keys)}")
check("logs 缓存 7 条", len(logs_keys) == 7, f"实际: {len(logs_keys)}")
check("diagnosis 缓存 7 条", len(diag_keys) == 7, f"实际: {len(diag_keys)}")
check("repair 缓存 7 条", len(repair_keys) == 7, f"实际: {len(repair_keys)}")

# 验证缓存内容结构
raw = r.get("langgraph:ops:session:demo-001")
data = json.loads(raw)
check("缓存 session 含 session_id", data.get("session_id") == "demo-001")
check("缓存 session 含 status", data.get("status") == "completed")
check("缓存 session 含 diagnosis_result", "diagnosis_result" in data)


# ================================================================
print()
print("=" * 60)
print("测试 2: file_store API 读取（Redis 缓存命中路径）")
print("=" * 60)

from src.app import file_store

sessions = file_store.list_sessions()
check("list_sessions 返回 7 条", len(sessions) == 7, f"实际: {len(sessions)}")

session = file_store.load_session("demo-004")
check("load_session 成功", session is not None)
check("load_session 含 session_id", session.get("session_id") == "demo-004")
check("load_session 状态 completed", session.get("status") == "completed")

logs = file_store.load_logs("demo-004")
check("load_logs 成功", logs is not None)
check("load_logs 含 summary", "summary" in logs)

diag = file_store.load_diagnosis("demo-004")
check("load_diagnosis 成功", diag is not None)

repair = file_store.load_repair("demo-004")
check("load_repair 成功", repair is not None)


# ================================================================
print()
print("=" * 60)
print("测试 3: 缓存失效 → 自动回源 MySQL")
print("=" * 60)

# 手动删除 demo-005 的 session 缓存
r.delete("langgraph:ops:session:demo-005")
check("已删除 demo-005 session 缓存", r.get("langgraph:ops:session:demo-005") is None)

# file_store 应自动从 MySQL 获取并回填缓存
session5 = file_store.load_session("demo-005")
check("MySQL 回源成功", session5 is not None)
check("回源数据 session_id 正确", session5.get("session_id") == "demo-005")

# 检查缓存已被回填
raw5 = r.get("langgraph:ops:session:demo-005")
check("缓存已自动回填", raw5 is not None)


# ================================================================
print()
print("=" * 60)
print("测试 4: file_store 写入（Write-Through 双写）")
print("=" * 60)

# 写入一条新数据
ok = file_store.save_session("test-e2e-001", {
    "session_id": "test-e2e-001",
    "status": "completed",
    "log_summary": {"total_count": 5, "error_count": 2},
    "diagnosis_result": {"risk_level": "medium", "faults": []},
    "repair_suggestion": {"actions": [], "summary": "测试数据"},
})
check("save_session 写入成功", ok)

# MySQL 中应存在
from src.storage import MySQLMemoryBackend
mysql = MySQLMemoryBackend()
mysql_data = mysql.load_ops_session("test-e2e-001")
check("MySQL 持久化成功", mysql_data is not None)
check("MySQL 数据 status 正确", mysql_data.get("status") == "completed")

# Redis 中应存在
redis_data = r.get("langgraph:ops:session:test-e2e-001")
check("Redis 缓存同步成功", redis_data is not None)
if redis_data:
    rd = json.loads(redis_data)
    check("Redis 缓存数据正确", rd.get("session_id") == "test-e2e-001")

# 写入日志
ok = file_store.save_logs("test-e2e-001", {
    "session_id": "test-e2e-001",
    "raw_text": "test log line",
    "summary": {"total_count": 1},
})
check("save_logs 写入成功", ok)

ok = file_store.save_diagnosis("test-e2e-001", {
    "session_id": "test-e2e-001",
    "diagnosis": {"faults": [], "risk_level": "low"},
})
check("save_diagnosis 写入成功", ok)

ok = file_store.save_repair("test-e2e-001", {
    "session_id": "test-e2e-001",
    "suggestion": {"actions": []},
})
check("save_repair 写入成功", ok)


# ================================================================
print()
print("=" * 60)
print("测试 5: 删除操作（双端删除）")
print("=" * 60)

ok = file_store.delete_session("test-e2e-001")
check("delete_session 成功", ok)

# MySQL 中应不存在
check("MySQL 已删除", mysql.load_ops_session("test-e2e-001") is None)

# Redis 中应不存在
check("Redis 缓存已清除", r.get("langgraph:ops:session:test-e2e-001") is None)


# ================================================================
print()
print("=" * 60)
print("测试 6: Agent 工作流运行（使用新存储层）")
print("=" * 60)

from src.app.workflow import run_diagnosis

test_logs = """2024-03-10 08:25:30 ERROR [app-server] Connection refused: Unable to connect to database
2024-03-10 08:26:00 ERROR [worker-3] OutOfMemoryError: Java heap space
2024-03-10 08:26:01 CRITICAL [monitor] System memory usage exceeded 95%"""

final_state = run_diagnosis(test_logs, "test-agent-run")
check("工作流执行成功", final_state is not None)
check("工作流状态 completed", final_state.get("workflow_status") == "completed")
check("log_summary 非空", bool(final_state.get("log_summary")))
check("diagnosis_result 非空", bool(final_state.get("diagnosis_result")))
check("repair_suggestion 非空", bool(final_state.get("repair_suggestion")))

# Agent 写入的数据应在 MySQL 中
agent_logs = file_store.load_logs("test-agent-run")
check("Agent 日志已持久化到 MySQL", agent_logs is not None)

agent_diag = file_store.load_diagnosis("test-agent-run")
check("Agent 诊断已持久化到 MySQL", agent_diag is not None)

agent_repair = file_store.load_repair("test-agent-run")
check("Agent 修复已持久化到 MySQL", agent_repair is not None)

# Redis 缓存中也应有
check("Agent 日志缓存存在", r.get("langgraph:ops:logs:test-agent-run") is not None)
check("Agent 诊断缓存存在", r.get("langgraph:ops:diagnosis:test-agent-run") is not None)
check("Agent 修复缓存存在", r.get("langgraph:ops:repair:test-agent-run") is not None)

# 清理测试数据
file_store.delete_session("test-agent-run")


# ================================================================
print()
print("=" * 60)
print("测试 7: 各场景数据完整性抽查")
print("=" * 60)

for sid in ["demo-001", "demo-003", "demo-005", "demo-007"]:
    s = file_store.load_session(sid)
    l = file_store.load_logs(sid)
    d = file_store.load_diagnosis(sid)
    rp = file_store.load_repair(sid)
    all_ok = all([s, l, d, rp])
    detail = ""
    if not all_ok:
        missing = []
        if not s: missing.append("session")
        if not l: missing.append("logs")
        if not d: missing.append("diagnosis")
        if not rp: missing.append("repair")
        detail = f"缺失: {', '.join(missing)}"
    check(f"{sid} 四类数据完整", all_ok, detail)

# demo-001: 应有故障
s1 = file_store.load_session("demo-001")
dr1 = s1.get("diagnosis_result", {})
check("demo-001 risk_level=critical", dr1.get("risk_level") == "critical")
check("demo-001 有故障", len(dr1.get("faults", [])) > 0)

# demo-007: 健康系统
s7 = file_store.load_session("demo-007")
dr7 = s7.get("diagnosis_result", {})
check("demo-007 risk_level=none", dr7.get("risk_level") == "none")
check("demo-007 无故障", len(dr7.get("faults", [])) == 0)


# ================================================================
print()
print("=" * 60)
total = PASS + FAIL
print(f"📊 测试结果: {PASS}/{total} 通过, {FAIL} 失败")
print("=" * 60)
if FAIL == 0:
    print("🎉 全部测试通过！数据流验证成功:")
    print("   JSON → 导入脚本 → MySQL → Redis → Agent/UI  ✅")
else:
    print(f"⚠️  {FAIL} 个测试失败，请检查")
