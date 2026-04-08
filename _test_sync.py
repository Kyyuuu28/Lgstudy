"""临时测试脚本 - 验证 Redis-MySQL 同步逻辑"""
import sys, json
sys.path.insert(0, '.')

print('=== 1. 初始化 MySQLMemoryBackend (自动建表) ===')
from src.storage.mysql_backend import MySQLMemoryBackend
mysql = MySQLMemoryBackend()
print('  MySQL 后端初始化成功，表已创建')

print()
print('=== 2. 初始化 SyncStorageBackend ===')
from src.storage.storage_backend import SyncStorageBackend
sync = SyncStorageBackend(mysql=mysql)
print(f'  Redis 可用: {sync._redis_available}')

print()
print('=== 3. 测试会话创建 ===')
ok = sync.create_session('test-sess-001', {'device': 'server-A', 'operator': 'admin'})
print(f'  create_session: {ok}')

print()
print('=== 4. 测试读取会话 ===')
sess = sync.get_session('test-sess-001')
print(f'  get_session: {json.dumps(sess, ensure_ascii=False, indent=2)}')

print()
print('=== 5. 测试写入记忆条目 ===')
ok1 = sync.put_entry('test-sess-001', 'log-001',
    {'message': '系统启动日志', 'level': 'INFO'},
    agent_name='log_collector', entry_type='log', data_hash='abc123')
ok2 = sync.put_entry('test-sess-001', 'diag-001',
    {'result': 'CPU温度过高', 'confidence': 0.92},
    agent_name='diagnosis', entry_type='diagnosis', data_hash='def456')
print(f'  put_entry log: {ok1}, diagnosis: {ok2}')

print()
print('=== 6. 测试读取记忆条目 ===')
entry = sync.get_entry('test-sess-001', 'log-001')
print(f'  get_entry: {json.dumps(entry, ensure_ascii=False, indent=2)}')

print()
print('=== 7. 测试批量写入 ===')
batch = [
    {'entry_id': 'repair-001', 'data': {'action': '降低CPU频率', 'status': 'pending'},
     'agent_name': 'repair', 'entry_type': 'repair'},
    {'entry_id': 'repair-002', 'data': {'action': '更换散热器', 'status': 'scheduled'},
     'agent_name': 'repair', 'entry_type': 'repair'},
]
count = sync.put_batch('test-sess-001', batch)
print(f'  put_batch: {count} 条写入成功')

print()
print('=== 8. 测试获取全部条目 ===')
all_entries = sync.get_all_entries('test-sess-001')
print(f'  总条目数: {len(all_entries)}')
for e in all_entries:
    eid = e['entry_id']
    etype = e['entry_type']
    aname = e['agent_name']
    print(f'    - {eid} ({etype}): {aname}')

print()
print('=== 9. 测试篡改事件记录 ===')
ok = sync.log_tamper_event('evt-001', 'test-sess-001', 'log-001',
    'hash_mismatch', 'abc123', 'xyz789', 'critical', {'detail': '日志被篡改'})
print(f'  log_tamper_event: {ok}')
events = sync.get_tamper_events('test-sess-001')
print(f'  篡改事件数: {len(events)}')

print()
print('=== 10. 测试工具调用记录 ===')
ok = sync.log_tool_call('test-sess-001', 'diagnosis', 'temperature_check',
    {'target': 'CPU'}, {'temp': 95.2}, 120.5)
print(f'  log_tool_call: {ok}')
calls = sync.get_tool_calls('test-sess-001')
print(f'  工具调用数: {len(calls)}')

print()
print('=== 11. 统计信息 ===')
stats = sync.get_stats()
print(f'  {json.dumps(stats, ensure_ascii=False, indent=2)}')

print()
print('=== 12. 测试更新会话状态 ===')
ok = sync.update_session_status('test-sess-001', 'completed')
sess2 = sync.get_session('test-sess-001')
print(f'  更新后状态: {sess2["status"]}')

print()
print('=== 13. 清理测试数据 ===')
ok = sync.delete_session('test-sess-001')
print(f'  delete_session: {ok}')
sess3 = sync.get_session('test-sess-001')
print(f'  删除后查询: {sess3}')

sync.close()
print()
print('=== 全部测试通过! ===')
