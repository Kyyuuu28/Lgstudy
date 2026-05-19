from __future__ import annotations

import json
import os
import uuid

from locust import FastHttpUser, between, task


SHARED_SESSION_MODE = os.getenv("LOCUST_SHARED_SESSION_MODE", "0") == "1"
TASK_MODE = os.getenv("LOCUST_TASK_MODE", "mixed").strip().lower()


def build_session_id() -> str:
    if SHARED_SESSION_MODE:
        return "locust-shared-session"
    return f"locust-{uuid.uuid4().hex[:10]}"


def _conflict_message(kind: str, session_id: str, detail: str) -> str:
    return f"conflict:{kind}: session={session_id} detail={detail}"


class DiagnoseApiUser(FastHttpUser):
    wait_time = between(0.5, 1.5)

    def on_start(self) -> None:
        response = self.client.get("/api/sample-logs", name="GET /api/sample-logs")
        if response.status_code == 200:
            self.sample_logs = response.json().get("logs", "")
        else:
            self.sample_logs = ""

    @task(5)
    def diagnose_workflow(self) -> None:
        if not self.sample_logs:
            self.on_start()
            if not self.sample_logs:
                return

        session_id = build_session_id()
        payload = {
            "session_id": session_id,
            "raw_logs": self.sample_logs,
        }

        with self.client.post("/api/diagnose", json=payload, name="POST /api/diagnose", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"status={response.status_code} body={response.text[:200]}")
                return
            data = response.json()
            if data.get("status") != "completed":
                response.failure(f"unexpected status={data.get('status')}")
                return
            if data.get("session_id") != session_id:
                response.failure(_conflict_message("diagnose-response", session_id, f"returned={data.get('session_id')}"))
                return
            response.success()

        with self.client.get(f"/api/session/{session_id}", name="GET /api/session/{id}", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"status={response.status_code} body={response.text[:200]}")
                return
            data = response.json()
            stored_session_id = data.get("session", {}).get("session_id") or data.get("session_id")
            if stored_session_id and stored_session_id != session_id:
                response.failure(_conflict_message("session-read", session_id, f"returned={stored_session_id}"))
                return
            response.success()

        with self.client.get(f"/api/memory/{session_id}", name="GET /api/memory/{id}", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"status={response.status_code} body={response.text[:200]}")
                return
            data = response.json()
            serialized = json.dumps(data, ensure_ascii=False, default=str)
            if session_id not in serialized and not data:
                response.failure(_conflict_message("memory-read", session_id, "empty-memory-state"))
                return
            response.success()

        self.client.delete(f"/api/session/{session_id}", name="DELETE /api/session/{id}")

    @task(2)
    def overview(self) -> None:
        if TASK_MODE == "diagnose-only":
            return
        self.client.get("/api/overview", name="GET /api/overview")

    @task(1)
    def sessions(self) -> None:
        if TASK_MODE == "diagnose-only":
            return
        self.client.get("/api/sessions", name="GET /api/sessions")