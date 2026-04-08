# 工作流动态结论测试日志

这份数据用于验证两件事：

1. 三个 Agent 是否真的参与处理
2. 结论是否会随着输入日志变化而变化，而不是固定输出静态结果

按“单组单测”的方式逐组复制到首页输入框测试。

---

## 场景 A：健康基线

用途：验证在无异常日志时，DiagnosisAgent 和 RepairAgent 不应输出严重故障或大量修复建议。

```text
2024-03-10 09:00:01 INFO [gateway] Application started successfully on port 8080
2024-03-10 09:00:05 INFO [gateway] Health check passed
2024-03-10 09:00:08 INFO [scheduler] Scheduled job cleanup executed successfully
2024-03-10 09:00:12 INFO [worker-1] Task completed in 132ms
2024-03-10 09:00:18 INFO [db-pool] Connection pool usage at 35%
2024-03-10 09:00:21 INFO [monitor] CPU 28%, memory 41%, disk 52%
```

预期观察：

- LogCollectorAgent：总条数为 6，error/critical 应接近 0
- DiagnosisAgent：应接近“未发现明显故障”
- RepairAgent：应接近“暂无需要修复的问题”或极少建议

---

## 场景 B：磁盘空间不足

用途：验证输入变化后，LogCollector 的统计和 Diagnosis/Repair 的结论都会变化。

```text
2024-03-10 09:12:01 WARNING [disk-monitor] Disk usage at 91% on /data partition
2024-03-10 09:12:08 ERROR [writer] Failed to append log file: No space left on device
2024-03-10 09:12:11 CRITICAL [disk-monitor] disk full on /data
2024-03-10 09:12:16 ERROR [backup] ENOSPC while creating archive /data/backup.tar.gz
2024-03-10 09:12:20 WARNING [cleanup] Temporary files growing rapidly under /data/tmp
```

预期观察：

- LogCollectorAgent：应统计出 warning/error/critical 明显增加
- DiagnosisAgent：应命中“磁盘空间不足”类故障
- RepairAgent：应出现清理日志、清理临时文件、扩容磁盘之类建议

---

## 场景 C：网络连接故障

用途：验证与场景 B 相比，Diagnosis 和 Repair 的结论必须切换为另一套故障类型，而不是仍输出磁盘问题。

```text
2024-03-10 09:20:03 ERROR [app-server] Connection refused: Unable to connect to service 10.0.1.50:9000
2024-03-10 09:20:05 ERROR [app-server] Connection timed out after 3000ms
2024-03-10 09:20:09 WARNING [gateway] Upstream retry attempt 1 failed
2024-03-10 09:20:13 ERROR [worker-2] ETIMEDOUT while requesting remote inventory service
2024-03-10 09:20:17 WARNING [dns] service endpoint lookup delayed by 2500ms
```

预期观察：

- LogCollectorAgent：条数仍可能接近 5，但 error_count 和 critical_count 分布不同于场景 B
- DiagnosisAgent：应命中“网络连接故障”或“请求超时”
- RepairAgent：应切换为检查目标服务、检查网络连通性、重建连接池之类建议

---

## 场景 D：内存溢出 + 进程崩溃

用途：验证高危故障会让风险等级和修复建议优先级明显升高。

```text
2024-03-10 09:31:01 ERROR [worker-3] OutOfMemoryError: Java heap space
2024-03-10 09:31:03 CRITICAL [monitor] System memory usage exceeded 96%
2024-03-10 09:31:06 CRITICAL [process-monitor] Worker process killed by OOM Killer (PID: 22451)
2024-03-10 09:31:08 ERROR [worker-3] Process restarted unexpectedly after crash
2024-03-10 09:31:12 WARNING [autoscaler] Restart count exceeded threshold: 4 within 2 minutes
```

预期观察：

- LogCollectorAgent：critical_count 应明显高于前几个场景
- DiagnosisAgent：应至少命中“内存溢出”“进程崩溃”
- RepairAgent：应优先出现重启服务、调整 JVM 参数、分析 heap dump 等建议

---

## 场景 E：认证/授权故障

用途：验证系统能识别安全/权限类问题，而不是把所有问题都归到网络或数据库。

```text
2024-03-10 09:40:02 ERROR [auth-service] authentication failed for user admin: token expired
2024-03-10 09:40:07 WARNING [gateway] Received 401 Unauthorized from identity provider
2024-03-10 09:40:12 ERROR [rbac] Forbidden access to /api/orders for role viewer
2024-03-10 09:40:17 WARNING [security] Repeated 403 responses detected for same client IP
2024-03-10 09:40:22 ERROR [auth-service] credential validation failed for refreshed token
```

预期观察：

- DiagnosisAgent：应命中“认证/授权故障”
- RepairAgent：应出现检查凭据、刷新/轮换凭据、检查权限策略等建议

---

## 场景 F：数据库故障

用途：验证数据库相关日志能触发和前面不同的修复动作。

```text
2024-03-10 09:50:01 ERROR [order-service] java.sql.SQLException: lock wait timeout exceeded
2024-03-10 09:50:04 ERROR [order-service] deadlock found when trying to get lock
2024-03-10 09:50:08 WARNING [db-pool] Active database connections reached 97/100
2024-03-10 09:50:12 ERROR [report-job] database query failed after 30s timeout
2024-03-10 09:50:16 WARNING [replica-check] replication lag increased to 18s
```

预期观察：

- DiagnosisAgent：应命中“数据库故障”
- RepairAgent：应切换为检查数据库状态、终止阻塞查询、优化 SQL 之类建议

---

## 场景 G：混合故障

用途：验证系统不是只会输出一个固定故障，而是会随着日志组合变化给出多种故障。

```text
2024-03-10 10:00:01 ERROR [worker-8] OutOfMemoryError: Java heap space
2024-03-10 10:00:04 ERROR [gateway] Connection timed out after 5000ms for /api/payment
2024-03-10 10:00:08 ERROR [auth-service] authentication failed for user ops: token expired
2024-03-10 10:00:11 CRITICAL [process-monitor] Worker process killed by OOM Killer (PID: 9981)
2024-03-10 10:00:14 WARNING [db-pool] Connection pool usage at 92%
2024-03-10 10:00:18 ERROR [report-job] database query timeout after 20s
```

预期观察：

- DiagnosisAgent：应同时出现多类故障，而不是只保留一条固定模板
- RepairAgent：应生成多条建议，并按优先级排序

---

## 场景 H：篡改演示输入

用途：专门验证“模拟攻击”和“重新读取”按钮下，第二栏结果是否真的变化。

先运行这一组：

```text
2024-03-10 10:10:01 ERROR [worker-3] OutOfMemoryError: Java heap space
2024-03-10 10:10:05 CRITICAL [monitor] System memory usage exceeded 95%
2024-03-10 10:10:08 ERROR [gateway] Connection timed out after 30000ms for /api/orders
2024-03-10 10:10:12 ERROR [auth-service] authentication failed for user admin: token expired
2024-03-10 10:10:16 ERROR [scheduler] FileNotFoundError: No such file or directory: '/etc/app/config.yml'
```

预期观察：

- 初始运行后：应是多故障结论
- 点击“模拟攻击”后：
  - 如果当前实现是真的动态分析，第二栏至少 LogCollector 的统计会变，Diagnosis/Repair 也应切换成另一套结论
  - 如果第二栏仍然基本不变，说明还存在“静态结论”问题
- 点击“重新读取”后：
  - 原始系统和安全系统应该出现可解释的分歧
  - 如果两边仍完全一样，说明重读逻辑没有真正闭环

---

## 推荐测试顺序

推荐最少执行这 4 组，就能快速判断系统是否存在静态结论：

1. 场景 A：健康基线
2. 场景 B：磁盘空间不足
3. 场景 D：内存溢出 + 进程崩溃
4. 场景 H：篡改演示输入

如果这 4 组跑出来的第二栏差异仍然不明显，就说明当前系统仍存在“Agent 结论未真正随数据变化”的问题。