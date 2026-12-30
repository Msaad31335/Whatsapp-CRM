"""Guard cross-module behavior through the application's production entry points."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import io
import json
import urllib.request

import pytest

from accounts import create_user
from app import create_app
from core import db
from followup_worker import run_once


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "outbox")
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    app = create_app({"DATABASE": str(tmp_path / "workspace.sqlite3"), "TESTING": True, "SECRET_KEY": "fixture"})
    with app.app_context():
        create_user("Test Admin", "admin@example.test", "admin", "test-admin-password")
        db().commit()
    return app


def login(client, email="admin@example.test", password="test-admin-password"):
    csrf = client.get("/api/session").json["csrf"]
    response = client.post("/api/login", json={"email": email, "password": password}, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json["csrf"]}


def test_staff_revocation_through_team_api(workspace):
    manager = workspace.test_client()
    staff = workspace.test_client()
    assert staff.get("/api/dashboard").status_code == 401
    auth = login(manager)
    new_staff = {"name":"Sales Staff", "email":"sales@example.test", "password":"test-staff-password", "role":"sales"}
    assert manager.post("/api/users", json=new_staff).status_code == 403
    uid = manager.post("/api/users", json=new_staff, headers=auth).json["id"]
    staff_auth = login(staff, new_staff["email"], new_staff["password"])
    assert staff.get("/api/audit").status_code == 403
    assert staff.post("/api/users", json={}, headers=staff_auth).status_code == 403
    assert staff.get("/api/leads").status_code == 200
    assert manager.patch(f"/api/users/{uid}", json={"active":False}, headers=auth).status_code == 200
    assert staff.get("/api/leads").status_code == 401
    assert manager.patch("/api/users/1", json={"role":"sales"}, headers=auth).status_code == 400


def test_dashboard_uses_filtered_lead_cohort_for_every_panel(workspace):
    client = workspace.test_client()
    auth = login(client)
    first = client.post("/api/leads", json={"name":"First lead", "company":"Mill", "email":"one@example.test",
                        "category":"Industrial","estimated_value":5000000,"capacity_kw":100}, headers=auth).json["lead"]["id"]
    client.post("/api/leads", json={"name":"Second lead","email":"two@example.test","category":"Residential",
                "status":"Won","estimated_value":200000,"won_value":195000}, headers=auth)
    client.post("/api/proposals", json={"lead_id":first,"title":"100 kW system","amount":5000000}, headers=auth)
    with workspace.app_context():
        db().execute("UPDATE leads SET created_at='2024-05-01T12:24:00Z' WHERE id=?", (first,))
        db().commit()
    response = client.get("/api/dashboard", query_string={"category":"Industrial","priority":"High",
                         "status":"Proposal Sent","owner_id":1,"from":"2024-05-01","to":"2024-05-01"})
    assert response.status_code == 200
    r = response.json
    assert (r["summary"]["total"],r["summary"]["won"],r["summary"]["proposals"]) == (1,0,1)
    assert r["summary"]["pipeline_value"] == 5000000
    assert [item["id"] for item in r["top"]] == [first]
    assert r["team"][0]["leads"] == 1
    assert sum(w["count"] for w in r["trend"]) == 1
    assert all(a["lead_id"] == first for a in r["recent"])
    assert client.get("/api/dashboard?from=2024-03-01&to=2024-02-01").status_code == 400
    assert client.get("/api/dashboard?to=invalid").status_code == 400


def test_provider_contracts_end_to_end_without_external_traffic(workspace, monkeypatch):
    for key, value in {
        "WHATSAPP_MODE":"live", "WHATSAPP_PHONE_NUMBER_ID":"1234567", "WHATSAPP_GRAPH_VERSION":"v23.0",
        "WHATSAPP_ACCESS_TOKEN":"offline-test-token", "WHATSAPP_TEMPLATE_PROPOSAL":"proposal_check",
        "WHATSAPP_TEMPLATE_LANGUAGE":"en_US", "WHATSAPP_APP_SECRET":"offline-secret",
        "WHATSAPP_VERIFY_TOKEN":"test-verify", "OLLAMA_MODEL":"test-model",
    }.items():
        monkeypatch.setenv(key, value)
    requests = []

    @contextmanager
    def transport(req, timeout):
        payload = json.loads(req.data)
        requests.append((req.full_url, payload))
        if req.full_url.endswith("/api/chat"):
            assert payload["model"] == "test-model"
            reply = {"message":{"content":json.dumps({"summary":"A 50 kW quotation is pending.",
                                                      "intent":"awaiting reply","topic":"proposal"})}}
        else:
            assert req.full_url == "https://graph.facebook.com/v23.0/1234567/messages"
            assert req.get_header("Authorization") == "Bearer offline-test-token"
            reply = {"messages":[{"id":"wamid.local.test"}]}
        yield io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(urllib.request, "urlopen", transport)
    client = workspace.test_client()
    auth = login(client)
    lead = client.post("/api/leads", json={"name":"Sana Example","phone":"+12025550107","capacity_kw":50,
                                            "wa_opt_in":True},headers=auth).json["lead"]
    due = datetime.now(timezone.utc) + timedelta(days=1)
    proposal = client.post("/api/proposals",json={"lead_id":lead["id"], "title":"50 kW rooftop",
                         "amount":3000000,"followup_at":due.isoformat()},headers=auth)
    assert proposal.status_code == 201
    insight = client.get(f"/api/leads/{lead['id']}/insights").json
    assert insight["source"] == "Ollama" and "Sana" in insight["draft"]
    with workspace.app_context():
        db().execute("UPDATE followups SET due_at='2020-01-01T00:00:00Z'")
        db().commit()
        assert run_once() == 1
    job = client.get("/api/followups").json["items"][0]
    assert job["status"] == "completed" and job["delivery_status"] == "accepted"
    assert requests[-1][1]["template"] == {"name":"proposal_check","language":{"code":"en_US"},"components":[
        {"type":"body","parameters":[{"type":"text","text":"Sana"}]}]}
    assert client.get("/api/proposals").json["proposals"][0]["amount"] == 3000000

