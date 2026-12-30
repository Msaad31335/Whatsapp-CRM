"""Exercise delivery safety, concurrent claims, signed webhook replay and local analysis."""
import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from flask import Flask

import automation
import core
import crm
from followup_worker import DeliveryError, run_once


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "outbox")
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test", DATABASE=str(tmp_path / "workspace.db"))
    core.install_hooks(app)
    app.register_blueprint(automation.bp)
    app.register_blueprint(crm.bp)
    with app.app_context():
        conn = core.db()
        conn.execute("PRAGMA journal_mode=WAL")
        from migrations import upgrade
        upgrade(conn)
        conn.execute("""INSERT INTO users(name,email,password_hash,role,created_at)
                     VALUES('Rep','rep@example.test','unused','sales',?)""", (core.now(),))
        conn.commit()
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(uid=1, version=1, csrf="token")
    client.environ_base["HTTP_X_CSRF_TOKEN"] = "token"
    response = client.post("/api/leads", json={"name": "Mira Rahman", "phone": "+923001234567",
                                               "capacity_kw": 42, "wa_opt_in": True})
    assert response.status_code == 201, response.json
    return app, client, response.json["lead"]["id"]


def schedule(client, lead_id, proposal_id=None):
    later = automation.utcstamp(datetime.now(timezone.utc) + timedelta(days=1))
    res = client.post("/api/followups", json={"lead_id": lead_id, "due_at": later, "proposal_id": proposal_id})
    assert res.status_code == 201, res.json
    return res.json["id"]


def make_due(app):
    with app.app_context():
        conn = core.db()
        conn.execute("UPDATE followups SET due_at='2001-01-01T00:00:00Z', retry_at=NULL")
        conn.commit()


def test_parallel_outbox_claim_and_history(workspace):
    app, client, lead_id = workspace
    schedule(client, lead_id)
    make_due(app)

    def process():
        with app.app_context():
            return run_once(sender=lambda *args: pytest.fail("An outbox job attempted an external send"))

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = [workers.submit(process) for _ in range(2)]
        assert sum(task.result() for task in results) == 1
    row = client.get("/api/followups").json["items"][0]
    assert (row["status"], row["delivery_status"], row["attempts"]) == ("completed", "local", 1)
    items = client.get(f"/api/leads/{lead_id}/messages").json["items"]
    assert len(items) == 1 and "Mira" in items[0]["body"]
    assert client.get(f"/api/leads/{lead_id}/insights").json["source"] == "Local rules"


def test_signed_optout_replay_and_notification(workspace, monkeypatch):
    app, client, lead_id = workspace
    schedule(client, lead_id)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1234")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "test-secret")
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "test-verify")
    path = "/webhooks/whatsapp"
    assert client.get(path, query_string={"hub.mode":"subscribe", "hub.verify_token":"test-verify",
                                          "hub.challenge":"905"}).data == b"905"
    value = {"metadata":{"phone_number_id":"1234"}, "messages":[
        {"from":"923001234567", "from_user_id":"PK.123", "type":"text", "id":"wamid.synthetic",
         "text":{"body":"Please stop contacting me."}, "timestamp":str(int(datetime.now(timezone.utc).timestamp()))}]}
    payload = json.dumps({"object":"whatsapp_business_account", "entry":[{"changes":[{"field":"messages","value":value}]}]}).encode()
    assert client.post(path, data=payload, content_type="application/json").status_code == 403
    headers = {"X-Hub-Signature-256":"sha256=" + hmac.new(b"test-secret", payload, hashlib.sha256).hexdigest()}
    for _ in range(2):
        assert client.post(path, data=payload, headers=headers, content_type="application/json").status_code == 200
    assert client.get("/api/followups").json["items"][0]["status"] == "cancelled"
    assert len(client.get(f"/api/leads/{lead_id}/messages").json["items"]) == 1
    lead = client.get(f"/api/leads/{lead_id}").json["lead"]
    assert lead["do_not_contact"] == 1 and lead["wa_opt_in"] == 0
    advice = client.get(f"/api/leads/{lead_id}/insights").json
    assert advice["intent"] == "opted out" and advice["draft"] == ""
    notes = client.get("/api/notifications").json["items"]
    assert len(notes) == 1 and notes[0]["read_at"] is None
    assert client.post(f"/api/notifications/{notes[0]['id']}/read").status_code == 200
    assert client.get("/api/notifications").json["items"][0]["read_at"]
    make_due(app)
    with app.app_context():
        assert run_once() == 0


def test_rechecks_proposal_and_matches_customer_reply(workspace):
    app, client, lead_id = workspace
    response = client.post("/api/proposals", json={"lead_id": lead_id, "title":"42 kW project", "amount":2_000_000})
    pid = response.json["proposal"]["id"]
    schedule(client, lead_id, pid)
    assert client.post(f"/api/leads/{lead_id}/messages", json={"text":"Can you offer a discount?"}).status_code == 201
    assert client.get("/api/proposals").json["proposals"][0]["status"] == "Responded"
    advice = client.get(f"/api/leads/{lead_id}/insights").json
    assert advice["requires_human"] and advice["intent"] == "commercial question"
    assert "sales specialist" in advice["draft"]
    schedule(client, lead_id)
    make_due(app)
    with app.app_context():
        conn = core.db()
        conn.execute("UPDATE leads SET wa_opt_in=0 WHERE id=?", (lead_id,))
        conn.commit()
        assert run_once() == 1
    assert all(job["status"] == "cancelled" for job in client.get("/api/followups").json["items"])


def test_retry_only_explicit_rate_rejections(workspace, monkeypatch):
    app, client, lead_id = workspace
    monkeypatch.setenv("WHATSAPP_MODE", "live")
    schedule(client, lead_id)
    make_due(app)
    def throttle(*args):
        raise DeliveryError("HTTP 429", retryable=True)
    def timeout(*args):
        raise DeliveryError("Delivery could not be confirmed.")
    with app.app_context():
        assert run_once(sender=throttle) == 1
    row = client.get("/api/followups").json["items"][0]
    assert row["status"] == "pending" and row["retry_at"]
    make_due(app)
    with app.app_context():
        assert run_once(sender=timeout) == 1
        assert run_once(sender=timeout) == 0
    failed = client.get("/api/followups").json["items"][0]
    assert failed["status"] == "failed" and failed["attempts"] == 2
    assert len(client.get("/api/notifications").json["items"]) == 1


def test_crashed_claim_needs_human_review(workspace):
    app, client, lead_id = workspace
    job_id = schedule(client, lead_id)
    with app.app_context():
        conn = core.db()
        conn.execute("UPDATE followups SET status='processing', claimed_at='2001-01-01T00:00:00Z' WHERE id=?", (job_id,))
        conn.commit()
        assert run_once() == 0
    row = client.get("/api/followups").json["items"][0]
    assert row["status"] == "failed" and row["delivery_status"] == "unknown"
    assert "Verify delivery" in client.get("/api/notifications").json["items"][0]["body"]


def test_delivery_receipts_are_monotonic(workspace, monkeypatch):
    app, client, lead_id = workspace
    monkeypatch.setenv("WHATSAPP_MODE", "live")
    schedule(client, lead_id)
    make_due(app)
    with app.app_context():
        assert run_once(sender=lambda *args: ("wamid.test", "Approved follow-up")) == 1
        conn = core.db()
        for status in ("read", "delivered", "failed"):
            automation._delivery_update(conn, {"id":"wamid.test", "status":status})
        conn.commit()
    job = client.get("/api/followups").json["items"][0]
    assert job["status"] == "completed" and job["delivery_status"] == "read"
