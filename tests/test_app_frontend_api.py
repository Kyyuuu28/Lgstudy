from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from src.app.api import app


client = TestClient(app)


def _create_session() -> tuple[str, dict]:
    sample_logs_response = client.get("/api/sample-logs")
    assert sample_logs_response.status_code == 200

    session_id = f"pytest-{uuid.uuid4().hex[:8]}"
    response = client.post(
        "/api/diagnose",
        json={
            "session_id": session_id,
            "raw_logs": sample_logs_response.json()["logs"],
        },
    )
    assert response.status_code == 200
    return session_id, response.json()


def _delete_session(session_id: str) -> None:
    client.delete(f"/api/session/{session_id}")


def test_index_serves_frontend_shell() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "智能日志运维系统" in response.text
    assert "/static/styles.css" in response.text
    assert "/static/app.js" in response.text
    assert "/api/monitoring/redirect" in response.text


def test_monitoring_endpoints_are_available() -> None:
    metrics_response = client.get("/metrics")
    assert metrics_response.status_code == 200
    assert "http_request_duration_seconds" in metrics_response.text

    link_response = client.get("/api/monitoring/link")
    assert link_response.status_code == 200
    assert link_response.json()["grafana_url"].startswith("http://")

    redirect_response = client.get("/api/monitoring/redirect", follow_redirects=False)
    assert redirect_response.status_code in {302, 307}
    assert redirect_response.headers["location"].startswith("http://")


def test_diagnose_workflow_returns_complete_payload() -> None:
    session_id, payload = _create_session()
    sample_logs = client.get("/api/sample-logs").json()["logs"]
    baseline_session_id = f"baseline-{uuid.uuid4().hex[:8]}"

    try:
        assert payload["status"] == "completed"
        assert payload["session_id"] == session_id
        assert payload["log_summary"]["total_count"] >= 10
        assert len(payload["diagnosis_result"]["faults"]) >= 3
        assert len(payload["repair_suggestion"]["actions"]) >= 1
        assert any(message["role"] == "RepairAgent" for message in payload["messages"])

        memory_response = client.get(f"/api/memory/{session_id}")
        assert memory_response.status_code == 200
        assert "channel_values" in memory_response.json()

        baseline_response = client.post(
            "/api/diagnose",
            json={
                "session_id": baseline_session_id,
                "raw_logs": sample_logs,
                "secure_mode": False,
            },
        )
        assert baseline_response.status_code == 200
    finally:
        _delete_session(session_id)
        _delete_session(baseline_session_id)


def test_session_bundle_and_overview_include_history_data() -> None:
    session_id, _payload = _create_session()

    try:
        list_response = client.get("/api/sessions")
        assert list_response.status_code == 200
        sessions = list_response.json()["sessions"]
        preview = next(session for session in sessions if session["session_id"] == session_id)
        assert preview["status"] == "completed"
        assert preview["fault_count"] >= 1
        assert preview["headline"]

        detail_response = client.get(f"/api/session/{session_id}")
        assert detail_response.status_code == 200
        detail = detail_response.json()
        assert detail["session_id"] == session_id
        assert detail["raw_logs"].startswith("2024-03-10")
        assert detail["diagnosis_record"]["diagnosis"]["faults"]
        assert detail["repair_record"]["suggestion"]["actions"]

        overview_response = client.get("/api/overview")
        assert overview_response.status_code == 200
        overview = overview_response.json()
        assert overview["metrics"]["total_sessions"] >= 1
        assert any(item["session_id"] == session_id for item in overview["recent_sessions"])
    finally:
        _delete_session(session_id)


def test_reload_verify_detail_includes_chain_report() -> None:
    sample_logs = client.get("/api/sample-logs").json()["logs"]
    compare_session_id = f"compare-{uuid.uuid4().hex[:8]}"

    response = client.post(
        "/api/run_both_systems",
        json={
            "session_id": compare_session_id,
            "raw_logs": sample_logs,
        },
    )
    assert response.status_code == 200
    payload = response.json()

    reload_response = client.get(
        "/api/reload_both",
        params={
            "original_session_id": payload["original_session_id"],
            "secure_session_id": payload["secure_session_id"],
        },
    )
    assert reload_response.status_code == 200

    data = reload_response.json()
    chain = data["secure"]["verify_detail"]["chain_integrity"]

    assert chain["is_consistent"] is True
    assert chain["report"]["all_valid"] is True
    assert chain["report"]["total"] >= 4
    assert any(item["step_type"] == "input" for item in chain["report"]["items"])
    assert all(
        {"stored_prev_chain_hash", "stored_chain_hash", "computed_chain_hash", "prev_link_matches", "chain_hash_match"}.issubset(item.keys())
        for item in chain["report"]["items"]
    )