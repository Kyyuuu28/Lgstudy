"""
Agent 3 - RepairAgent

职责：
  1. 从 LangGraph State 中读取诊断结果
  2. 根据故障类型生成修复建议
  3. 给出立即处置措施和预防性建议
  4. 将结果写入 State（Memory）
  5. 持久化到文件存储
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List

from langchain_core.messages import AIMessage

from src.app import file_store
from src.app.models import RepairAction, RepairSuggestion

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------ #
#  修复建议知识库（按故障类型）
# ------------------------------------------------------------------ #

REPAIR_KNOWLEDGE: Dict[str, Dict[str, Any]] = {
    "内存溢出": {
        "actions": [
            {
                "title": "紧急重启受影响服务",
                "description": "立即重启内存溢出的服务进程释放内存",
                "command": "systemctl restart <service-name>",
                "priority": "high",
                "estimated_impact": "服务短暂中断 (< 30s)",
                "risk": "low",
            },
            {
                "title": "调整JVM堆内存参数",
                "description": "增大 -Xmx 参数或优化 GC 策略",
                "command": "修改启动脚本: -Xmx4g -XX:+UseG1GC",
                "priority": "medium",
                "estimated_impact": "需要重启生效",
                "risk": "low",
            },
            {
                "title": "排查内存泄漏",
                "description": "使用 heap dump 分析内存使用情况",
                "command": "jmap -dump:format=b,file=heap.hprof <pid>",
                "priority": "medium",
                "estimated_impact": "分析过程可能影响性能",
                "risk": "medium",
            },
        ],
        "immediate": ["立即重启服务恢复可用性", "监控内存使用趋势"],
        "preventive": ["配置内存告警阈值 (80%)", "定期进行内存泄漏检测", "优化对象池和缓存策略"],
    },
    "网络连接故障": {
        "actions": [
            {
                "title": "检查目标服务状态",
                "description": "确认下游服务是否正常运行",
                "command": "curl -s -o /dev/null -w '%{http_code}' http://<target>:port/health",
                "priority": "high",
                "estimated_impact": "无影响（只读检查）",
                "risk": "low",
            },
            {
                "title": "检查网络连通性",
                "description": "排查防火墙规则和网络路由",
                "command": "telnet <target-host> <port> && traceroute <target-host>",
                "priority": "high",
                "estimated_impact": "无影响",
                "risk": "low",
            },
            {
                "title": "重启连接池",
                "description": "清理并重建数据库/HTTP 连接池",
                "command": "应用层触发连接池刷新",
                "priority": "medium",
                "estimated_impact": "短暂连接中断",
                "risk": "low",
            },
        ],
        "immediate": ["确认下游服务可用性", "检查DNS解析"],
        "preventive": ["配置连接池健康检查", "设置合理的连接超时", "部署多可用区冗余"],
    },
    "磁盘空间不足": {
        "actions": [
            {
                "title": "清理过期日志文件",
                "description": "删除 30 天前的日志文件释放磁盘空间",
                "command": "find /var/log -name '*.log' -mtime +30 -delete",
                "priority": "high",
                "estimated_impact": "立即释放磁盘空间",
                "risk": "low",
            },
            {
                "title": "清理临时文件",
                "description": "删除 /tmp 下的过期临时文件",
                "command": "find /tmp -type f -mtime +7 -delete",
                "priority": "high",
                "estimated_impact": "立即释放空间",
                "risk": "medium",
            },
            {
                "title": "扩容磁盘",
                "description": "在线扩展存储卷容量",
                "command": "云控制台操作或 LVM 扩容",
                "priority": "medium",
                "estimated_impact": "长期解决方案",
                "risk": "low",
            },
        ],
        "immediate": ["清理大文件释放空间", "检查磁盘使用率最高的目录"],
        "preventive": ["配置日志轮转策略", "设置磁盘使用率告警 (85%)", "定期清理归档数据"],
    },
    "CPU过载": {
        "actions": [
            {
                "title": "定位高CPU进程",
                "description": "找出消耗CPU最多的进程和线程",
                "command": "top -H -p <pid> 或 perf top",
                "priority": "high",
                "estimated_impact": "无影响（只读分析）",
                "risk": "low",
            },
            {
                "title": "临时限制CPU使用",
                "description": "使用 cgroups 限制进程CPU使用率",
                "command": "cgset -r cpu.cfs_quota_us=50000 <cgroup>",
                "priority": "medium",
                "estimated_impact": "降低目标进程性能",
                "risk": "medium",
            },
        ],
        "immediate": ["定位高CPU消耗的进程", "确认是否有异常任务"],
        "preventive": ["配置CPU使用率告警", "优化计算密集型代码", "考虑水平扩容"],
    },
    "请求超时": {
        "actions": [
            {
                "title": "检查下游服务响应时间",
                "description": "排查超时请求的调用链路",
                "command": "查看 APM 监控或 trace 日志",
                "priority": "high",
                "estimated_impact": "无影响",
                "risk": "low",
            },
            {
                "title": "调整超时配置",
                "description": "适当增大超时阈值或添加重试机制",
                "command": "修改配置文件中的 timeout 参数",
                "priority": "medium",
                "estimated_impact": "需要重启/热加载配置",
                "risk": "low",
            },
        ],
        "immediate": ["检查当前请求延迟指标", "确认是否为网络抖动"],
        "preventive": ["配置请求超时告警", "引入熔断降级机制", "优化慢查询"],
    },
    "代码异常": {
        "actions": [
            {
                "title": "定位异常代码",
                "description": "根据堆栈信息定位出错的代码行",
                "command": "检查异常堆栈中的业务代码部分",
                "priority": "high",
                "estimated_impact": "无影响",
                "risk": "low",
            },
            {
                "title": "添加空值检查",
                "description": "在关键路径添加参数校验和空值保护",
                "command": "代码修复后发布热修复版本",
                "priority": "medium",
                "estimated_impact": "需要发布新版本",
                "risk": "low",
            },
        ],
        "immediate": ["确认异常影响范围", "检查近期代码变更"],
        "preventive": ["加强代码评审", "完善单元测试覆盖", "引入静态代码分析"],
    },
    "认证/授权故障": {
        "actions": [
            {
                "title": "检查凭据有效性",
                "description": "确认 Token/证书是否过期",
                "command": "检查证书有效期和 Token 过期时间",
                "priority": "high",
                "estimated_impact": "无影响",
                "risk": "low",
            },
            {
                "title": "刷新/轮换凭据",
                "description": "重新生成或轮换认证凭据",
                "command": "更新密钥/证书并重启服务",
                "priority": "high",
                "estimated_impact": "需要重启服务",
                "risk": "medium",
            },
        ],
        "immediate": ["确认哪些凭据失效", "检查权限策略变更"],
        "preventive": ["配置凭据过期提醒", "实施凭据自动轮换", "使用密钥管理服务"],
    },
    "数据库故障": {
        "actions": [
            {
                "title": "检查数据库状态",
                "description": "确认数据库服务运行状态和连接数",
                "command": "SHOW PROCESSLIST; SHOW ENGINE INNODB STATUS;",
                "priority": "high",
                "estimated_impact": "无影响",
                "risk": "low",
            },
            {
                "title": "终止阻塞查询",
                "description": "杀掉长时间运行的阻塞查询",
                "command": "KILL <blocking_thread_id>;",
                "priority": "high",
                "estimated_impact": "阻塞查询将被终止",
                "risk": "medium",
            },
        ],
        "immediate": ["检查数据库连接数", "排查死锁和慢查询"],
        "preventive": ["优化SQL查询性能", "配置连接池参数", "定期进行索引优化"],
    },
    "进程崩溃": {
        "actions": [
            {
                "title": "重启崩溃进程",
                "description": "立即重启崩溃的服务进程",
                "command": "systemctl restart <service-name>",
                "priority": "high",
                "estimated_impact": "服务恢复，短暂中断",
                "risk": "low",
            },
            {
                "title": "分析 core dump",
                "description": "使用 gdb 分析 core dump 定位崩溃原因",
                "command": "gdb <binary> <core-file>",
                "priority": "medium",
                "estimated_impact": "无影响（事后分析）",
                "risk": "low",
            },
        ],
        "immediate": ["立即重启服务", "检查系统 OOM Killer 日志"],
        "preventive": ["配置进程健康检查和自动重启", "设置资源使用限制", "定期更新依赖库"],
    },
    "文件缺失": {
        "actions": [
            {
                "title": "恢复缺失文件",
                "description": "从备份或版本控制中恢复文件",
                "command": "git checkout -- <file-path> 或从备份恢复",
                "priority": "high",
                "estimated_impact": "文件恢复后服务正常",
                "risk": "low",
            },
        ],
        "immediate": ["确认缺失文件列表", "检查是否有备份"],
        "preventive": ["配置文件完整性检查", "定期备份关键配置", "使用配置中心管理配置文件"],
    },
}


def _generate_suggestions(diagnosis: Dict[str, Any]) -> RepairSuggestion:
    """根据诊断结果生成修复建议"""
    faults = diagnosis.get("faults", [])

    all_actions: List[RepairAction] = []
    all_immediate: List[str] = []
    all_preventive: List[str] = []
    action_id = 1

    for fault in faults:
        fault_type = fault.get("fault_type", "")
        knowledge = REPAIR_KNOWLEDGE.get(fault_type)

        if knowledge:
            for act in knowledge["actions"]:
                all_actions.append(RepairAction(
                    action_id=action_id,
                    title=f"[{fault_type}] {act['title']}",
                    description=act["description"],
                    command=act["command"],
                    priority=act["priority"],
                    estimated_impact=act["estimated_impact"],
                    risk=act["risk"],
                ))
                action_id += 1
            all_immediate.extend(knowledge["immediate"])
            all_preventive.extend(knowledge["preventive"])
        else:
            # 未知故障类型的通用建议
            all_actions.append(RepairAction(
                action_id=action_id,
                title=f"[{fault_type}] 人工排查",
                description=f"针对「{fault_type}」故障进行人工排查",
                command="请联系相关团队进行排查",
                priority="medium",
                estimated_impact="视具体情况而定",
                risk="low",
            ))
            action_id += 1
            all_immediate.append(f"人工排查「{fault_type}」问题")
            all_preventive.append(f"建立「{fault_type}」的监控告警")

    # 按优先级排序
    priority_order = {"high": 0, "medium": 1, "low": 2}
    all_actions.sort(key=lambda a: priority_order.get(a.priority, 99))

    # 去重
    all_immediate = list(dict.fromkeys(all_immediate))
    all_preventive = list(dict.fromkeys(all_preventive))

    if all_actions:
        summary = f"共生成 {len(all_actions)} 条修复建议，{len(all_immediate)} 条立即处置措施。"
    else:
        summary = "系统运行正常，暂无需要修复的问题。"
        all_preventive = ["继续保持现有监控策略", "定期进行系统健康检查"]

    return RepairSuggestion(
        actions=all_actions,
        summary=summary,
        immediate_actions=all_immediate,
        preventive_measures=all_preventive,
    )


def repair_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """RepairAgent —— LangGraph 图节点函数

    从 state["diagnosis_result"] 读取诊断结果，生成修复建议。
    结果写入 state["repair_suggestion"] 并追加到 messages。
    """
    session_id = state.get("session_id", "unknown")
    diagnosis_result = state.get("diagnosis_result", {})

    logger.info("[RepairAgent] 开始生成修复建议 session=%s", session_id)

    suggestion = _generate_suggestions(diagnosis_result)

    # 持久化
    file_store.save_repair(session_id, {
        "session_id": session_id,
        "suggestion": suggestion.model_dump(),
        "generated_at": datetime.now().isoformat(),
    })

    # 构建消息
    parts = [f"🔧 修复建议生成完成\n  {suggestion.summary}\n"]
    if suggestion.immediate_actions:
        parts.append("  ⚡ 立即处置:")
        for act in suggestion.immediate_actions:
            parts.append(f"    • {act}")
    if suggestion.actions:
        parts.append("\n  📋 修复步骤:")
        for act in suggestion.actions[:5]:
            parts.append(f"    {act.action_id}. [{act.priority.upper()}] {act.title}")
        if len(suggestion.actions) > 5:
            parts.append(f"    ... 共 {len(suggestion.actions)} 条")

    msg_content = "\n".join(parts)

    return {
        "messages": [AIMessage(content=msg_content, name="RepairAgent")],
        "repair_suggestion": suggestion.model_dump(),
        "workflow_status": "completed",
    }
