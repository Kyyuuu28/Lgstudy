"""Redis + MySQL 双层同步 端到端检测"""
import sys, json, uuid, time
sys.path.insert(0, '.')

print('=' * 60)
print('Redis + MySQL 双层同步 端到端检测')
print('=' * 60)

from src.storage.storage_backend import SyncStorageBackend
from src.storage.redis_backend import RedisMemoryBackend
from src.storage.mysql_backend import MySQLMemoryBackend

mysql = MySQLMemoryBackend()
redis_be = RedisMemoryBackend()
sync = SyncStorageBackend(mysql=mysql, redis=redis_be)

errors = []

# [1] 连接状态
print('\n[1] 连接状态检测')
stats = sync.get_stats()
redis_ok = stats.get('redis_available', False)
print(f'    Redis 可用: {redis_ok}')
print(f'    MySQL 统计: sessions={stats.get("total_sessions","?")}, entries={stats.get("total_entries","?")}')
if not redis_ok:
    errors.append('Redis 不可用')

# [2] Write-Through 会话
print('\n[2] Write-Through 写入测试')
sid = f'sync-test-{uuid.uuid4().hex[:8]}'
sync.create_session(sid, {'purpose': 'sync_test'})
mysql_session = mysql.get_session(sid)
redis_session = redis_be.get_session_meta(sid)
print(f'    MySQL 会话: {"OK" if mysql_session else "FAIL"}')
print(f'    Redis 缓存: {"OK" if redis_session else "FAIL"}')
if not mysql_session:
    errors.append('MySQL 会话写入失败')
if not redis_session:
    errors.append('Redis 会话缓存失败')

# [3] 记忆条目 Write-Through
print('\n[3] 记忆条目 Write-Through 测试')
eid = 'entry-001'
sync.put_entry(sid, eid, {'key': 'value', 'ts': time.time()},
               agent_name='test_agent', entry_type='state', data_hash='abc123')
mysql_entry = mysql.get_entry(sid, eid)
redis_entry = redis_be.get_entry(sid, eid)
print(f'    MySQL 条目: {"OK" if mysql_entry else "FAIL"}')
print(f'    Redis 缓存: {"OK" if redis_entry else "FAIL"}')
if not mysql_entry:
    errors.append('MySQL 记忆条目写入失败')
if not redis_entry:
    errors.append('Redis 记忆条目缓存失败')

# [4] Cache-Aside 读取
print('\n[4] Cache-Aside 读取测试（应命中 Redis 缓存）')
cached = sync.get_entry(sid, eid)
print(f'    sync.get_entry: {"OK" if cached else "FAIL"}')

# [5] 缓存未命中 -> MySQL 回源 -> 回填
print('\n[5] 缓存未命中 -> MySQL 回源 -> 回填缓存')
redis_be.delete_entry(sid, eid)
redis_gone = redis_be.get_entry(sid, eid)
print(f'    Redis 清除确认: {"已清除" if redis_gone is None else "未清除"}')
backfill = sync.get_entry(sid, eid)
print(f'    sync.get_entry(回源MySQL): {"OK" if backfill else "FAIL"}')
redis_refill = redis_be.get_entry(sid, eid)
print(f'    Redis 自动回填: {"OK" if redis_refill else "FAIL"}')
if not backfill:
    errors.append('MySQL 回源失败')
if not redis_refill:
    errors.append('Redis 回填缓存失败')

# [6] 批量写入
print('\n[6] 批量写入 put_batch 测试')
batch = [
    {'entry_id': 'batch-01', 'data': {'x': 1}, 'agent_name': 'a1'},
    {'entry_id': 'batch-02', 'data': {'x': 2}, 'agent_name': 'a2'},
    {'entry_id': 'batch-03', 'data': {'x': 3}, 'agent_name': 'a3'},
]
cnt = sync.put_batch(sid, batch)
print(f'    写入数量: {cnt}')
mysql_all = mysql.get_all_entries(sid)
print(f'    MySQL 总条目数: {len(mysql_all)}')
r_b1 = redis_be.get_entry(sid, 'batch-01')
r_b3 = redis_be.get_entry(sid, 'batch-03')
print(f'    Redis batch-01: {"OK" if r_b1 else "FAIL"}')
print(f'    Redis batch-03: {"OK" if r_b3 else "FAIL"}')

# [7] 审计数据（仅 MySQL）
print('\n[7] 审计数据（篡改事件 - 仅持久层）')
sync.log_tamper_event('evt-' + uuid.uuid4().hex[:6], sid, eid,
                      'replay_attack', 'hash_a', 'hash_b', 'critical', {'detail': 'test'})
events = sync.get_tamper_events(session_id=sid)
print(f'    篡改事件: {len(events)} 条 {"OK" if events else "FAIL"}')

# [8] 工具调用记录
print('\n[8] 工具调用记录（仅持久层）')
sync.log_tool_call(sid, 'diag_agent', 'search_tool', {'q': 'test'}, {'result': 'ok'}, 42.5)
calls = sync.get_tool_calls(sid)
print(f'    工具调用: {len(calls)} 条 {"OK" if calls else "FAIL"}')

# [9] 删除同步
print('\n[9] 删除同步测试（双端同时删除）')
sync.delete_entry(sid, 'batch-01')
mysql_del = mysql.get_entry(sid, 'batch-01')
redis_del = redis_be.get_entry(sid, 'batch-01')
print(f'    MySQL batch-01: {"已删除" if mysql_del is None else "未删除!"}')
print(f'    Redis batch-01: {"已删除" if redis_del is None else "未删除!"}')
if mysql_del is not None:
    errors.append('MySQL 删除失败')
if redis_del is not None:
    errors.append('Redis 删除同步失败')

# [10] 预热缓存
print('\n[10] 预热缓存 warm_cache 测试')
redis_be.delete_session(sid)
warmed = sync.warm_cache(sid)
print(f'    回填条目数: {warmed}')
redis_after = redis_be.get_entry(sid, eid)
print(f'    预热后读取: {"OK" if redis_after else "FAIL"}')

# 清理
sync.delete_session(sid)

# 汇总
print('\n' + '=' * 60)
if errors:
    print(f'检测完成，发现 {len(errors)} 个问题:')
    for e in errors:
        print(f'  X {e}')
else:
    print('ALL PASS - Redis + MySQL 双层同步全部正常工作!')
print('=' * 60)
