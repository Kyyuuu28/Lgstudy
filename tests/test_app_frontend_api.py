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
    assert "应用层智能日志运维系统" in response.text
    assert "/static/styles.css" in response.text
    assert "/static/app.js" in response.text


def test_diagnose_workflow_returns_complete_payload() -> None:
    session_id, payload = _create_session()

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
    finally:
        _delete_session(session_id)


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