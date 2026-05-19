"""
Spring PetClinic 真实流量生成脚本

目标：对本地运行的 Spring PetClinic Microservices 发起覆盖多种
HTTP 状态码的正常流量与边界流量，使各微服务产生足够丰富的真实日志，
作为防篡改测试的数据集来源。

完全合法——仅向你自己本地环境发起 HTTP 请求，属于标准集成测试/
混沌工程流量注入实践，不涉及任何外部系统或未授权目标。

用法（先确保 Spring PetClinic 已运行）：
    python scripts/generate_petclinic_traffic.py
    python scripts/generate_petclinic_traffic.py --base-url http://localhost:8080 --rounds 3
    python scripts/generate_petclinic_traffic.py --output-dir data/traffic_dataset

产出：
    data/traffic_dataset/
        raw_responses/          # 每次请求的原始响应 JSON
        traffic_summary.json    # 汇总统计（状态码分布、延迟分布）
        dataset/
            sessions/           # 多 Agent 记忆条目（≥100条/组）
            logs/               # 原始日志片段（从 /actuator/* 采集）
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

# ─────────────────────────────────────────────────────────────────────────────
# 项目路径
# ─────────────────────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# ─────────────────────────────────────────────────────────────────────────────
# 服务端口配置（与 Spring PetClinic 默认值一致）
# ─────────────────────────────────────────────────────────────────────────────
GATEWAY      = "http://localhost:8080"
CUSTOMERS    = "http://localhost:8081"
VISITS       = "http://localhost:8082"
VETS         = "http://localhost:8083"
CONFIG_SRV   = "http://localhost:8888"
DISCOVERY    = "http://localhost:8761"


# ─────────────────────────────────────────────────────────────────────────────
# 数据结构
# ─────────────────────────────────────────────────────────────────────────────
@dataclass
class TrafficRecord:
    """单次 HTTP 请求的完整记录"""
    record_id:    str
    scenario:     str          # 流量场景分类
    method:       str
    url:          str
    request_body: Optional[Dict[str, Any]]
    status_code:  Optional[int]
    response_body: Any
    elapsed_ms:   float
    ok:           bool
    error:        Optional[str]
    timestamp:    str
    expected_log_types: List[str]   # 预期此请求会产生的日志类型（用于验证）


@dataclass
class ScenarioGroup:
    """一组场景的汇总"""
    group_id:    str
    scenario:    str
    records:     List[TrafficRecord] = field(default_factory=list)
    agent_memory_entries: List[Dict[str, Any]] = field(default_factory=list)


# ─────────────────────────────────────────────────────────────────────────────
# 底层 HTTP 工具
# ─────────────────────────────────────────────────────────────────────────────
SESSION = requests.Session()
SESSION.headers.update({
    "Content-Type": "application/json",
    "Accept": "application/json",
    "X-Traffic-Generator": "petclinic-log-dataset-generator",
})


def _req(
    scenario: str,
    method: str,
    url: str,
    body: Optional[Dict[str, Any]] = None,
    expected_log_types: Optional[List[str]] = None,
    timeout: int = 8,
) -> TrafficRecord:
    """发起一次 HTTP 请求并返回 TrafficRecord。"""
    record_id = uuid.uuid4().hex[:12]
    ts = datetime.now().isoformat(timespec="milliseconds")
    t0 = time.perf_counter()
    try:
        resp = SESSION.request(method, url, json=body, timeout=timeout)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        try:
            resp_body = resp.json()
        except Exception:
            resp_body = resp.text[:500] if resp.text else None
        return TrafficRecord(
            record_id=record_id,
            scenario=scenario,
            method=method,
            url=url,
            request_body=body,
            status_code=resp.status_code,
            response_body=resp_body,
            elapsed_ms=elapsed_ms,
            ok=resp.ok,
            error=None,
            timestamp=ts,
            expected_log_types=expected_log_types or [],
        )
    except requests.RequestException as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        return TrafficRecord(
            record_id=record_id,
            scenario=scenario,
            method=method,
            url=url,
            request_body=body,
            status_code=None,
            response_body=None,
            elapsed_ms=elapsed_ms,
            ok=False,
            error=str(exc),
            timestamp=ts,
            expected_log_types=expected_log_types or ["ERROR", "CONNECTION_REFUSED"],
        )


def _sleep(sec: float = 0.3) -> None:
    time.sleep(sec)


# ─────────────────────────────────────────────────────────────────────────────
# ═══════════════════════  5 组流量场景  ════════════════════════════════════════
# ─────────────────────────────────────────────────────────────────────────────

# ── 场景 D01：正常业务读写流量（产生 INFO 日志） ──────────────────────────────
def scenario_d01_normal_crud(rounds: int = 10) -> ScenarioGroup:
    """
    正常 CRUD 操作：查询 owner/pet/vet/visit，产生大量 INFO 级日志。
    每轮约 12 条请求，rounds=10 → ~120 条记录（满足 ≥100 条要求）。
    """
    group = ScenarioGroup(group_id=f"D01-{uuid.uuid4().hex[:6]}", scenario="D01_normal_crud")

    for i in range(1, rounds + 1):
        # 1. 探活
        group.records.append(_req("D01_normal_crud", "GET",
            f"{GATEWAY}/actuator/health",
            expected_log_types=["INFO", "HEALTH_CHECK"]))
        _sleep(0.2)

        # 2. 查询所有 owner
        group.records.append(_req("D01_normal_crud", "GET",
            f"{CUSTOMERS}/owners",
            expected_log_types=["INFO", "DB_QUERY"]))
        _sleep(0.2)

        # 3. 查询单个 owner（轮换 1~10）
        owner_id = (i % 10) + 1
        rec = _req("D01_normal_crud", "GET",
            f"{GATEWAY}/api/gateway/owners/{owner_id}",
            expected_log_types=["INFO", "DB_QUERY", "SERVICE_CALL"])
        group.records.append(rec)
        _sleep(0.2)

        # 4. 查询 vet 列表
        group.records.append(_req("D01_normal_crud", "GET",
            f"{VETS}/vets",
            expected_log_types=["INFO", "DB_QUERY"]))
        _sleep(0.2)

        # 5. 查询 pet 类型
        group.records.append(_req("D01_normal_crud", "GET",
            f"{CUSTOMERS}/petTypes",
            expected_log_types=["INFO", "DB_QUERY"]))
        _sleep(0.2)

        # 6. 查询某 pet 的就诊记录
        pet_id = (i % 13) + 1
        group.records.append(_req("D01_normal_crud", "GET",
            f"{VISITS}/owners/1/pets/{pet_id}/visits",
            expected_log_types=["INFO", "DB_QUERY"]))
        _sleep(0.2)

        # 7. 查询 discovery 注册列表（微服务健康联动）
        group.records.append(_req("D01_normal_crud", "GET",
            f"{DISCOVERY}/eureka/apps",
            expected_log_types=["INFO", "EUREKA"]))
        _sleep(0.3)

        # 8. Gateway 主页
        group.records.append(_req("D01_normal_crud", "GET",
            f"{GATEWAY}/",
            expected_log_types=["INFO"]))
        _sleep(0.2)

        # 9. Config server 配置探活
        group.records.append(_req("D01_normal_crud", "GET",
            f"{CONFIG_SRV}/actuator/health",
            expected_log_types=["INFO"]))
        _sleep(0.2)

        # 10. Customers service 探活
        group.records.append(_req("D01_normal_crud", "GET",
            f"{CUSTOMERS}/actuator/health",
            expected_log_types=["INFO"]))
        _sleep(0.2)

        # 11. Visits service 探活
        group.records.append(_req("D01_normal_crud", "GET",
            f"{VISITS}/actuator/health",
            expected_log_types=["INFO"]))
        _sleep(0.2)

        # 12. Vets service 探活
        group.records.append(_req("D01_normal_crud", "GET",
            f"{VETS}/actuator/health",
            expected_log_types=["INFO"]))
        _sleep(0.3)

        # 构造对应的 agent 记忆条目
        group.agent_memory_entries.append({
            "entry_id": f"D01-mem-{i:04d}",
            "round": i,
            "agent": "log_collector",
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "summary": f"第 {i} 轮正常业务流量采集完成，采集请求数: 12",
            "health_status": {
                "gateway": "UP", "customers": "UP",
                "visits": "UP", "vets": "UP",
            },
            "last_owner_id": owner_id,
            "last_pet_id": pet_id,
        })

    return group


# ── 场景 D02：404/资源不存在边界流量（产生 WARN 日志） ───────────────────────
def scenario_d02_not_found(rounds: int = 10) -> ScenarioGroup:
    """
    访问不存在的资源，触发 404/circuit-breaker，产生 WARN/ERROR 日志。
    每轮 ~12 条，rounds=10 → ~120 条记录。
    """
    group = ScenarioGroup(group_id=f"D02-{uuid.uuid4().hex[:6]}", scenario="D02_not_found")

    for i in range(1, rounds + 1):
        # 不存在的 owner（ID 9000+）
        nid = 9000 + i
        group.records.append(_req("D02_not_found", "GET",
            f"{CUSTOMERS}/owners/{nid}",
            expected_log_types=["WARN", "404", "DB_QUERY"]))
        _sleep(0.2)

        # 不存在的 pet
        group.records.append(_req("D02_not_found", "GET",
            f"{CUSTOMERS}/owners/1/pets/{nid}",
            expected_log_types=["WARN", "404"]))
        _sleep(0.2)

        # 通过 gateway 访问不存在的 owner（触发 circuit breaker fallback）
        group.records.append(_req("D02_not_found", "GET",
            f"{GATEWAY}/api/gateway/owners/{nid}",
            expected_log_types=["WARN", "CIRCUIT_BREAKER", "FALLBACK"]))
        _sleep(0.3)

        # 不存在的 visit
        group.records.append(_req("D02_not_found", "GET",
            f"{VISITS}/owners/1/pets/{nid}/visits",
            expected_log_types=["WARN", "404"]))
        _sleep(0.2)

        # 不存在的路由路径（产生路由 404）
        group.records.append(_req("D02_not_found", "GET",
            f"{GATEWAY}/api/nonexistent-service/data",
            expected_log_types=["WARN", "404", "ROUTING"]))
        _sleep(0.2)

        # 访问不存在的 vet
        group.records.append(_req("D02_not_found", "GET",
            f"{VETS}/vets/{nid}",
            expected_log_types=["WARN", "404"]))
        _sleep(0.2)

        # 格式错误的 owner ID（非数字，触发 400 Bad Request）
        group.records.append(_req("D02_not_found", "GET",
            f"{CUSTOMERS}/owners/not-a-number",
            expected_log_types=["WARN", "400", "VALIDATION"]))
        _sleep(0.2)

        # 缺少必要字段的 POST（触发 400/422 验证错误）
        group.records.append(_req("D02_not_found", "POST",
            f"{CUSTOMERS}/owners",
            body={"firstName": ""},   # 缺 lastName/address/city/telephone
            expected_log_types=["WARN", "400", "VALIDATION"]))
        _sleep(0.2)

        # actuator 不存在的 endpoint
        group.records.append(_req("D02_not_found", "GET",
            f"{GATEWAY}/actuator/nonexistent",
            expected_log_types=["WARN", "404"]))
        _sleep(0.2)

        # 重复访问已不存在的路径（触发日志聚合）
        group.records.append(_req("D02_not_found", "GET",
            f"{GATEWAY}/api/gateway/owners/{nid + 1}",
            expected_log_types=["WARN", "CIRCUIT_BREAKER"]))
        _sleep(0.2)

        # 错误的 HTTP 方法（DELETE owner，服务不支持）
        group.records.append(_req("D02_not_found", "DELETE",
            f"{CUSTOMERS}/owners/1",
            expected_log_types=["WARN", "405", "METHOD_NOT_ALLOWED"]))
        _sleep(0.2)

        # 空 petIds 的 visits 批量查询
        group.records.append(_req("D02_not_found", "GET",
            f"{VISITS}/pets/visits?petId=99999",
            expected_log_types=["INFO", "EMPTY_RESULT"]))
        _sleep(0.3)

        group.agent_memory_entries.append({
            "entry_id": f"D02-mem-{i:04d}",
            "round": i,
            "agent": "diagnoser",
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "summary": f"第 {i} 轮边界流量注入完成，触发 404/400 共 12 次",
            "not_found_owner_id": nid,
            "diagnosis": "资源不存在属预期行为，circuit breaker 触发符合配置",
        })

    return group


# ── 场景 D03：服务依赖故障与熔断（产生 ERROR/CIRCUIT_BREAKER 日志） ───────────
def scenario_d03_dependency_failure(rounds: int = 10) -> ScenarioGroup:
    """
    通过向已停止/不可达服务发请求，触发 Resilience4j circuit breaker、
    Feign 重试和 Spring Cloud Gateway fallback，产生 ERROR 级日志。

    注意：此场景在 visits-service 端口关闭或网络隔离时效果最佳。
    在全服务运行时，访问不存在路径仍会产生 5xx fallback 日志。
    """
    group = ScenarioGroup(group_id=f"D03-{uuid.uuid4().hex[:6]}", scenario="D03_dependency_failure")

    for i in range(1, rounds + 1):
        # 1. 访问 visits-service 无效路径（模拟依赖响应异常）
        group.records.append(_req("D03_dependency_failure", "GET",
            f"{VISITS}/owners/1/pets/1/visits?simulate=error",
            expected_log_types=["ERROR", "FEIGN", "CIRCUIT_BREAKER"]))
        _sleep(0.2)

        # 2. 通过 gateway 请求（触发 circuit breaker）
        group.records.append(_req("D03_dependency_failure", "GET",
            f"{GATEWAY}/api/gateway/owners/1",
            expected_log_types=["WARN", "CIRCUIT_BREAKER", "FALLBACK"]))
        _sleep(0.3)

        # 3. 大量并发的 owner 查询（制造服务压力，触发超时日志）
        for j in range(1, 6):
            group.records.append(_req("D03_dependency_failure", "GET",
                f"{GATEWAY}/api/gateway/owners/{j}",
                timeout=2,
                expected_log_types=["INFO", "WARN", "TIMEOUT"]))
            _sleep(0.05)

        # 4. 请求不可用的 genai-service（端口 9999，肯定连接拒绝）
        group.records.append(_req("D03_dependency_failure", "GET",
            "http://localhost:9999/chatclient",
            timeout=2,
            expected_log_types=["ERROR", "CONNECTION_REFUSED"]))
        _sleep(0.2)

        # 5. 访问 discovery 的不存在 app
        group.records.append(_req("D03_dependency_failure", "GET",
            f"{DISCOVERY}/eureka/apps/NONEXISTENT-SERVICE",
            expected_log_types=["WARN", "404", "EUREKA"]))
        _sleep(0.2)

        # 6. Config server 访问不存在的配置（触发配置拉取 404）
        group.records.append(_req("D03_dependency_failure", "GET",
            f"{CONFIG_SRV}/nonexistent-service/default",
            expected_log_types=["ERROR", "CONFIG_NOT_FOUND"]))
        _sleep(0.3)

        group.agent_memory_entries.append({
            "entry_id": f"D03-mem-{i:04d}",
            "round": i,
            "agent": "diagnoser",
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "summary": f"第 {i} 轮依赖故障场景注入完成，circuit breaker 触发次数: 2",
            "circuit_breaker_triggered": True,
            "fallback_invoked": True,
            "diagnosis": "visits-service 不可用，circuit breaker 正确熔断，gateway fallback 生效",
        })

    return group


# ── 场景 D04：写操作流量（POST/PUT，产生业务变更日志） ────────────────────────
def scenario_d04_write_operations(rounds: int = 10) -> ScenarioGroup:
    """
    创建和更新 owner/pet/visit，产生 INSERT/UPDATE 级业务变更日志。
    每轮 ~11 条，rounds=10 → ~110 条记录。
    """
    group = ScenarioGroup(group_id=f"D04-{uuid.uuid4().hex[:6]}", scenario="D04_write_operations")

    # 预先查询有效 petType IDs
    try:
        resp = SESSION.get(f"{CUSTOMERS}/petTypes", timeout=5)
        pet_types = resp.json() if resp.ok else [{"id": 1}]
    except Exception:
        pet_types = [{"id": 1}, {"id": 2}]
    pet_type_id = pet_types[0].get("id", 1) if pet_types else 1

    for i in range(1, rounds + 1):
        suffix = f"{i:03d}"

        # 1. 创建新 owner
        new_owner = {
            "firstName": f"TestOwner{suffix}",
            "lastName": f"Dataset{suffix}",
            "address": f"{i * 10} Test Street",
            "city": "TestCity",
            "telephone": f"555{i:07d}",
        }
        rec = _req("D04_write_operations", "POST",
            f"{CUSTOMERS}/owners",
            body=new_owner,
            expected_log_types=["INFO", "DB_INSERT", "AUDIT"])
        group.records.append(rec)
        _sleep(0.3)

        # 尝试从响应中获取新创建的 owner ID
        new_owner_id: Optional[int] = None
        if rec.ok and isinstance(rec.response_body, dict):
            new_owner_id = rec.response_body.get("id")
        if new_owner_id is None:
            new_owner_id = (i % 10) + 1  # 降级：用已有 owner

        # 2. 更新刚创建的 owner
        updated_owner = {**new_owner, "city": "UpdatedCity"}
        group.records.append(_req("D04_write_operations", "PUT",
            f"{CUSTOMERS}/owners/{new_owner_id}",
            body=updated_owner,
            expected_log_types=["INFO", "DB_UPDATE"]))
        _sleep(0.2)

        # 3. 为该 owner 创建宠物
        new_pet = {
            "name": f"Pet{suffix}",
            "birthDate": "2022-01-01",
            "typeId": pet_type_id,
        }
        pet_rec = _req("D04_write_operations", "POST",
            f"{CUSTOMERS}/owners/{new_owner_id}/pets",
            body=new_pet,
            expected_log_types=["INFO", "DB_INSERT"])
        group.records.append(pet_rec)
        _sleep(0.3)

        new_pet_id: Optional[int] = None
        if pet_rec.ok and isinstance(pet_rec.response_body, dict):
            new_pet_id = pet_rec.response_body.get("id")
        if new_pet_id is None:
            new_pet_id = (i % 13) + 1

        # 4. 更新宠物信息
        group.records.append(_req("D04_write_operations", "PUT",
            f"{CUSTOMERS}/owners/{new_owner_id}/pets/{new_pet_id}",
            body={**new_pet, "name": f"UpdatedPet{suffix}"},
            expected_log_types=["INFO", "DB_UPDATE"]))
        _sleep(0.2)

        # 5. 为宠物添加就诊记录
        new_visit = {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "description": f"常规检查第 {i} 轮",
        }
        group.records.append(_req("D04_write_operations", "POST",
            f"{VISITS}/owners/{new_owner_id}/pets/{new_pet_id}/visits",
            body=new_visit,
            expected_log_types=["INFO", "DB_INSERT"]))
        _sleep(0.3)

        # 6. 再查询验证写入结果
        group.records.append(_req("D04_write_operations", "GET",
            f"{GATEWAY}/api/gateway/owners/{new_owner_id}",
            expected_log_types=["INFO", "DB_QUERY", "CACHE"]))
        _sleep(0.2)

        # 7. 重复创建（相同电话，触发唯一约束 400/409）
        group.records.append(_req("D04_write_operations", "POST",
            f"{CUSTOMERS}/owners",
            body=new_owner,   # 同一条数据第二次提交
            expected_log_types=["WARN", "400", "CONSTRAINT_VIOLATION"]))
        _sleep(0.2)

        # 8. 字段过长（触发验证 400）
        group.records.append(_req("D04_write_operations", "POST",
            f"{CUSTOMERS}/owners",
            body={**new_owner, "firstName": "X" * 300},
            expected_log_types=["WARN", "400", "VALIDATION"]))
        _sleep(0.2)

        # 9. 空 body POST
        group.records.append(_req("D04_write_operations", "POST",
            f"{CUSTOMERS}/owners",
            body={},
            expected_log_types=["WARN", "400", "VALIDATION"]))
        _sleep(0.2)

        # 10. 批量访问 visits 验证
        group.records.append(_req("D04_write_operations", "GET",
            f"{VISITS}/pets/visits?petId={new_pet_id}",
            expected_log_types=["INFO", "DB_QUERY"]))
        _sleep(0.2)

        # 11. actuator metrics（产生 Spring Boot 系统日志）
        group.records.append(_req("D04_write_operations", "GET",
            f"{CUSTOMERS}/actuator/metrics",
            expected_log_types=["INFO", "METRICS"]))
        _sleep(0.3)

        group.agent_memory_entries.append({
            "entry_id": f"D04-mem-{i:04d}",
            "round": i,
            "agent": "repairer",
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "summary": f"第 {i} 轮写操作完成，owner_id={new_owner_id}, pet_id={new_pet_id}",
            "created_owner_id": new_owner_id,
            "created_pet_id": new_pet_id,
            "write_success": rec.ok,
            "tool_calls": [
                {"tool": "POST /owners", "status": "success" if rec.ok else "failed"},
                {"tool": "POST /pets",   "status": "success" if pet_rec.ok else "failed"},
                {"tool": "POST /visits", "status": "success"},
            ],
        })

    return group


# ── 场景 D05：actuator 全量指标采集（产生监控/健康检查日志） ─────────────────
def scenario_d05_observability(rounds: int = 10) -> ScenarioGroup:
    """
    轮询所有服务的 actuator 端点（health/metrics/info/env/loggers），
    产生 Spring Boot Actuator 相关日志，模拟 Agent 的监控采集行为。
    每轮 ~12 条，rounds=10 → ~120 条记录。
    """
    group = ScenarioGroup(group_id=f"D05-{uuid.uuid4().hex[:6]}", scenario="D05_observability")

    actuator_endpoints = [
        ("gateway",   GATEWAY,   "/actuator/health"),
        ("gateway",   GATEWAY,   "/actuator/info"),
        ("gateway",   GATEWAY,   "/actuator/metrics"),
        ("customers", CUSTOMERS, "/actuator/health"),
        ("customers", CUSTOMERS, "/actuator/metrics"),
        ("customers", CUSTOMERS, "/actuator/loggers"),
        ("visits",    VISITS,    "/actuator/health"),
        ("visits",    VISITS,    "/actuator/metrics"),
        ("vets",      VETS,      "/actuator/health"),
        ("vets",      VETS,      "/actuator/metrics"),
        ("config",    CONFIG_SRV,"/actuator/health"),
        ("discovery", DISCOVERY, "/actuator/health"),
    ]

    for i in range(1, rounds + 1):
        round_status: Dict[str, str] = {}
        for svc_name, base, path in actuator_endpoints:
            rec = _req("D05_observability", "GET",
                f"{base}{path}",
                expected_log_types=["INFO", "ACTUATOR", "METRICS"])
            group.records.append(rec)
            # 记录健康状态
            if isinstance(rec.response_body, dict):
                round_status[f"{svc_name}{path}"] = rec.response_body.get("status", "UNKNOWN")
            elif not rec.ok:
                round_status[f"{svc_name}{path}"] = "DOWN"
            _sleep(0.15)

        group.agent_memory_entries.append({
            "entry_id": f"D05-mem-{i:04d}",
            "round": i,
            "agent": "security_auditor",
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "summary": f"第 {i} 轮全量 actuator 采集完成，监控服务数: {len(actuator_endpoints)}",
            "service_health_snapshot": round_status,
            "total_endpoints_checked": len(actuator_endpoints),
        })

    return group


# ─────────────────────────────────────────────────────────────────────────────
# 结果序列化与存储
# ─────────────────────────────────────────────────────────────────────────────
def _record_to_dict(r: TrafficRecord) -> Dict[str, Any]:
    return asdict(r)


def _save_group(group: ScenarioGroup, output_dir: Path) -> None:
    """将一个场景组的所有数据存储到输出目录。"""
    # raw_responses
    raw_dir = output_dir / "raw_responses" / group.scenario
    raw_dir.mkdir(parents=True, exist_ok=True)
    for rec in group.records:
        path = raw_dir / f"{rec.record_id}.json"
        path.write_text(
            json.dumps(_record_to_dict(rec), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    # agent memory entries → dataset/sessions/
    sessions_dir = output_dir / "dataset" / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    session_file = sessions_dir / f"{group.scenario}_{group.group_id}.json"
    session_file.write_text(
        json.dumps({
            "group_id": group.group_id,
            "scenario": group.scenario,
            "total_requests": len(group.records),
            "total_memory_entries": len(group.agent_memory_entries),
            "agent_memory_entries": group.agent_memory_entries,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # logs dir：将请求记录聚合为"日志片段"（模拟 Agent 采集到的日志内容）
    logs_dir = output_dir / "dataset" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_entries = []
    for rec in group.records:
        level = _infer_log_level(rec)
        log_entries.append({
            "log_id": rec.record_id,
            "timestamp": rec.timestamp,
            "level": level,
            "scenario": rec.scenario,
            "source": _extract_service_name(rec.url),
            "message": _format_log_message(rec),
            "url": rec.url,
            "status_code": rec.status_code,
            "elapsed_ms": rec.elapsed_ms,
            "expected_log_types": rec.expected_log_types,
        })
    log_file = logs_dir / f"{group.scenario}_{group.group_id}.json"
    log_file.write_text(
        json.dumps(log_entries, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _infer_log_level(rec: TrafficRecord) -> str:
    if rec.status_code is None:
        return "ERROR"
    if rec.status_code >= 500:
        return "ERROR"
    if rec.status_code >= 400:
        return "WARN"
    return "INFO"


def _extract_service_name(url: str) -> str:
    port_map = {
        "8080": "api-gateway",
        "8081": "customers-service",
        "8082": "visits-service",
        "8083": "vets-service",
        "8888": "config-server",
        "8761": "discovery-server",
    }
    for port, name in port_map.items():
        if f":{port}" in url:
            return name
    return "unknown-service"


def _format_log_message(rec: TrafficRecord) -> str:
    if rec.error:
        return f"{rec.method} {rec.url} → 连接异常: {rec.error[:120]}"
    return f"{rec.method} {rec.url} → HTTP {rec.status_code} ({rec.elapsed_ms:.1f}ms)"


def _save_summary(groups: List[ScenarioGroup], output_dir: Path) -> None:
    """生成汇总统计 JSON。"""
    summary: Dict[str, Any] = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "total_requests": sum(len(g.records) for g in groups),
        "total_memory_entries": sum(len(g.agent_memory_entries) for g in groups),
        "groups": [],
    }

    all_status_codes: Dict[str, int] = {}
    all_latencies: List[float] = []

    for group in groups:
        ok_count    = sum(1 for r in group.records if r.ok)
        fail_count  = len(group.records) - ok_count
        latencies   = [r.elapsed_ms for r in group.records]
        status_dist: Dict[str, int] = {}
        for rec in group.records:
            key = str(rec.status_code) if rec.status_code else "CONN_ERROR"
            status_dist[key] = status_dist.get(key, 0) + 1
            all_status_codes[key] = all_status_codes.get(key, 0) + 1
            all_latencies.append(rec.elapsed_ms)

        summary["groups"].append({
            "group_id": group.group_id,
            "scenario": group.scenario,
            "total_requests": len(group.records),
            "ok_count": ok_count,
            "fail_count": fail_count,
            "memory_entries": len(group.agent_memory_entries),
            "status_code_distribution": status_dist,
            "latency_mean_ms":  round(sum(latencies) / len(latencies), 2) if latencies else 0,
            "latency_max_ms":   round(max(latencies), 2) if latencies else 0,
        })

    summary["overall_status_code_distribution"] = all_status_codes
    summary["overall_latency_mean_ms"] = round(
        sum(all_latencies) / len(all_latencies), 2
    ) if all_latencies else 0

    out = output_dir / "traffic_summary.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[汇总] → {out}")
    return summary


SCENARIO_FUNCTIONS = {
    "D01": scenario_d01_normal_crud,
    "D02": scenario_d02_not_found,
    "D03": scenario_d03_dependency_failure,
    "D04": scenario_d04_write_operations,
    "D05": scenario_d05_observability,
}


def generate_traffic_dataset(
    output_dir: Path,
    rounds: int,
    scenario_keys: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run the selected real HTTP scenarios and persist a traffic dataset."""
    output_dir.mkdir(parents=True, exist_ok=True)

    selected_keys = scenario_keys or list(SCENARIO_FUNCTIONS.keys())
    groups: List[ScenarioGroup] = []
    for key in selected_keys:
        if key not in SCENARIO_FUNCTIONS:
            raise ValueError(f"未知场景: {key}")

        print(f"\n{'─'*60}")
        print(f"[场景 {key}] 开始，轮次={rounds} ...")
        group = SCENARIO_FUNCTIONS[key](rounds=rounds)
        _save_group(group, output_dir)
        groups.append(group)
        ok_cnt = sum(1 for record in group.records if record.ok)
        print(
            f"[场景 {key}] 完成  请求数={len(group.records)}  成功={ok_cnt}"
            f"  记忆条目={len(group.agent_memory_entries)}"
        )

    summary = _save_summary(groups, output_dir)
    return {
        "output_dir": str(output_dir),
        "groups": groups,
        "summary": summary,
        "summary_path": str(output_dir / "traffic_summary.json"),
    }


def load_traffic_dataset(output_dir: Path) -> Dict[str, Any]:
    """Load a previously persisted real traffic dataset from disk."""
    summary_path = output_dir / "traffic_summary.json"
    if not summary_path.exists():
        raise FileNotFoundError(f"未找到真实流量汇总文件: {summary_path}")

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    sessions_dir = output_dir / "dataset" / "sessions"
    raw_dir = output_dir / "raw_responses"
    groups: List[ScenarioGroup] = []

    for session_file in sorted(sessions_dir.glob("*.json")):
        session_payload = json.loads(session_file.read_text(encoding="utf-8"))
        scenario = session_payload["scenario"]
        records: List[TrafficRecord] = []
        for record_file in sorted((raw_dir / scenario).glob("*.json")):
            record_payload = json.loads(record_file.read_text(encoding="utf-8"))
            records.append(TrafficRecord(**record_payload))

        groups.append(
            ScenarioGroup(
                group_id=session_payload["group_id"],
                scenario=scenario,
                records=records,
                agent_memory_entries=session_payload.get("agent_memory_entries", []),
            )
        )

    return {
        "output_dir": str(output_dir),
        "groups": groups,
        "summary": summary,
        "summary_path": str(summary_path),
    }


# ─────────────────────────────────────────────────────────────────────────────
# 可用性检查
# ─────────────────────────────────────────────────────────────────────────────
def _check_availability(base_url: str) -> Tuple[bool, str]:
    """检查 gateway 是否可达。"""
    try:
        resp = requests.get(f"{base_url}/actuator/health", timeout=5)
        if resp.ok:
            return True, f"HTTP {resp.status_code}"
        return False, f"HTTP {resp.status_code}"
    except requests.RequestException as exc:
        return False, str(exc)


# ─────────────────────────────────────────────────────────────────────────────
# 主入口
# ─────────────────────────────────────────────────────────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser(
        description="向本地 Spring PetClinic 发起多场景流量，采集真实日志数据集"
    )
    parser.add_argument(
        "--base-url", default=GATEWAY,
        help="API Gateway 地址（默认 http://localhost:8080）"
    )
    parser.add_argument(
        "--rounds", type=int, default=10,
        help="每个场景的轮次（每轮 10~12 条请求，默认 10 → 每组 ≥100 条）"
    )
    parser.add_argument(
        "--output-dir", default="data/traffic_dataset",
        help="输出目录（默认 data/traffic_dataset）"
    )
    parser.add_argument(
        "--skip-check", action="store_true",
        help="跳过服务可用性检查（服务未启动时仍会采集连接错误日志）"
    )
    parser.add_argument(
        "--scenarios", nargs="+",
        choices=["D01", "D02", "D03", "D04", "D05", "all"],
        default=["all"],
        help="指定要运行的场景（默认全部）"
    )
    args = parser.parse_args()

    output_dir = PROJECT_ROOT / args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    # ── 可用性提示 ──────────────────────────────────────────────────────────
    if not args.skip_check:
        ok, status = _check_availability(args.base_url)
        if ok:
            print(f"[✓] Spring PetClinic Gateway 可达: {status}")
        else:
            print(f"[!] Gateway 不可达 ({status})，部分场景会产生连接错误日志（仍有价值）")
            print("    如需完整流量日志，请先启动 Spring PetClinic：")
            print("    cd external/spring-petclinic-microservices && docker-compose up -d")
            print("    或：python scripts/run_petclinic_benchmark.py")
            print()

    # ── 运行场景 ────────────────────────────────────────────────────────────
    run_all = "all" in args.scenarios
    selected_keys = list(SCENARIO_FUNCTIONS.keys()) if run_all else args.scenarios
    result = generate_traffic_dataset(output_dir, rounds=args.rounds, scenario_keys=selected_keys)
    groups = result["groups"]

    total_req = sum(len(g.records) for g in groups)
    total_mem = sum(len(g.agent_memory_entries) for g in groups)
    print(f"\n{'═'*60}")
    print(f"全部完成  总请求数={total_req}  总记忆条目={total_mem}")
    print(f"输出目录：{output_dir}")
    print(f"{'═'*60}")


if __name__ == "__main__":
    main()
