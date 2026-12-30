"""Integration checks for the Phase 1 outreach policy using local, synthetic records."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import io
import json
from unittest.mock import patch

import pytest

from app import create_app
from automation_rules import instant, next_open, utcstamp
from core import db
from followup_worker import DeliveryError, run_once


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "outbox")
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    app = create_app({"TESTING": True, "SECRET_KEY": "test-session", "DATABASE": str(tmp_path / "crm.db")})
    with app.app_context():
        conn = db()
        for name, role in (("Amina", "manager"), ("Sales rep", "sales")):
            conn.execute(
                "INSERT INTO users(name,email,password_hash,role,created_at) VALUES(?,?,?,?,?)",
                (name, role + "@example.invalid", "fixture", role, utcstamp()),
            )
        conn.commit()
    client = app.test_client()
    client.environ_base["HTTP_X_CSRF_TOKEN"] = "fixture"
    sign_as(client, 1)
    lead = client.post(
        "/api/leads",
        json={
            "name": "Fixture Customer",
            "phone": "+12025550107",
            "owner_id": 1,
            "wa_opt_in": True,
            "consent_source": "Synthetic acceptance exercise",
        },
    ).json["lead"]
    return app, client, lead["id"]


def sign_as(client, uid):
    with client.session_transaction() as session:
        session.update(uid=uid, version=1, csrf="fixture")


def change(client, **values):
    res = client.patch(
        "/api/settings", json={"reason": "Verify a synthetic outreach policy.", "settings": values}
    )
    assert res.status_code == 200, res.json


def due(app, job):
    with app.app_context():
        conn = db()
        conn.execute(
            "UPDATE followups SET due_at=?,retry_at=NULL WHERE id=?", ("2020-01-01T00:00:00Z", job)
        )
        conn.commit()


def schedule(client, lead, pid=None):
    body = {"lead_id": lead, "due_at": utcstamp(datetime.now(timezone.utc) + timedelta(days=1))}
    if pid:
        body["proposal_id"] = pid
    result = client.post("/api/followups", json=body)
    assert result.status_code == 201, result.json
    return result.json["id"]


def jobs(client):
    return {j["id"]: j for j in client.get("/api/followups").json["items"]}


def webhook(client, monkeypatch, value):
    secret = "fixture-signature-key"
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "12345")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", secret)
    value = dict(value, metadata={"phone_number_id": "12345"})
    body = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"field": "messages", "value": value}]}],
        }
    ).encode()
    signed = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    result = client.post(
        "/webhooks/whatsapp",
        data=body,
        content_type="application/json",
        headers={"X-Hub-Signature-256": signed},
    )
    assert result.status_code == 200, result.json


def test_actual_contact_defaults_and_overdue_activity(desk):
    app, client, lid = desk
    contact = datetime.now(timezone.utc) - timedelta(hours=4)
    at = utcstamp(contact)
    result = client.post(f"/api/leads/{lid}/contact", json={"contact_at": at})
    assert result.status_code == 201, result.json
    jid = result.json["scheduling"]["id"]
    assert instant(jobs(client)[jid]["due_at"]) == instant(at) + timedelta(days=2)
    assert client.post(f"/api/leads/{lid}/contact", json={"contact_at": at}).status_code == 200
    assert len(jobs(client)) == 1
    other = client.post(
        "/api/leads", json={"name": "Old enquiry", "email": "overdue@example.invalid"}
    ).json["lead"]["id"]
    missed = client.post(
        f"/api/leads/{other}/contact", json={"contact_at": utcstamp(contact - timedelta(days=5))}
    )
    assert missed.status_code == 201 and missed.json["scheduling"]["id"] is None
    assert "already due" in missed.json["scheduling"]["message"]
    assert client.get(f"/api/leads/{other}").json["lead"]["initial_contact_at"]


def test_business_hours_skip_weekend_and_reschedule_existing_due_work(desk):
    app, client, lid = desk
    cfg = {"timezone": "Asia/Karachi", "working_days": [0, 1, 2, 3, 4], "opens": "09:00", "closes": "17:00"}
    assert utcstamp(next_open(instant("2025-01-03T12:05:00Z"), cfg)) == "2025-01-06T04:00:00Z"
    jid = schedule(client, lid)
    due(app, jid)
    day = datetime.now(timezone.utc).weekday()
    change(client, timezone="UTC", working_days=[(day + 2) % 7])
    with app.app_context():
        assert run_once() == 1
    row = jobs(client)[jid]
    assert row["status"] == "pending" and row["attempts"] == 0
    assert instant(row["due_at"]).weekday() == (day + 2) % 7


def test_pause_approval_and_bounded_sequence(desk):
    app, client, lid = desk
    jid = schedule(client, lid)
    due(app, jid)
    change(client, approval_required=True, max_reminders=2, sequence_days=[1], automation_enabled=False)
    with app.app_context():
        assert run_once() == 0
    assert jobs(client)[jid]["status"] == "pending"
    change(client, automation_enabled=True)
    with app.app_context():
        assert run_once() == 0
    assert jobs(client)[jid]["approval_status"] == "pending"
    assert client.post(f"/api/followups/{jid}/approve").status_code == 200
    with app.app_context():
        assert run_once() == 1
    second = next(j for j in jobs(client).values() if j["id"] != jid)
    assert second["sequence_no"] == 2 and second["approval_status"] == "pending"
    assert abs((instant(second["due_at"]) - datetime.now(timezone.utc)).total_seconds() - 86400) < 8
    due(app, second["id"])
    assert client.post(f"/api/followups/{second['id']}/approve").status_code == 200
    with app.app_context():
        assert run_once() == 1
    assert len(jobs(client)) == 2
    fresh = schedule(client, lid)
    due(app, fresh)
    client.post(f"/api/followups/{fresh}/approve")
    with app.app_context():
        assert run_once() == 1
    assert jobs(client)[fresh]["status"] == "cancelled"
    assert "Maximum" in jobs(client)[fresh]["error"]


def test_ambiguous_reply_holds_until_staff_association(desk):
    app, client, lid = desk
    proposal_ids = []
    for title in ("Rooftop proposal", "Carport proposal"):
        response = client.post("/api/proposals", json={"lead_id": lid, "title": title, "amount": 400000})
        proposal_ids.append(response.json["proposal"]["id"])
    js = jobs(client)
    assert len(js) == 2
    reply = client.post(f"/api/leads/{lid}/messages", json={"text": "Please call me about one proposal."})
    message = reply.json["id"]
    assert all(j["hold_reason"] for j in jobs(client).values() if j["status"] == "pending")
    assert all(p["status"] == "Awaiting response" for p in client.get("/api/proposals").json["proposals"])
    replacement = schedule(client, lid, proposal_ids[1])
    due(app, replacement)
    with app.app_context():
        assert run_once() == 0
    chosen = client.post(
        f"/api/leads/{lid}/messages/{message}/associate", json={"proposal_id": proposal_ids[0]}
    )
    assert chosen.status_code == 200
    history = {p["id"]: p for p in client.get("/api/proposals").json["proposals"]}
    assert history[proposal_ids[0]]["status"] == "Responded"
    assert history[proposal_ids[1]]["status"] == "Awaiting response"
    assert jobs(client)[replacement]["hold_reason"] == ""
    with app.app_context():
        assert run_once() == 1
    assert jobs(client)[replacement]["status"] == "completed"


def test_dispatch_fence_releases_writer_and_replays_early_receipt(desk, monkeypatch):
    app, client, lid = desk
    monkeypatch.setenv("WHATSAPP_MODE", "live")
    first = schedule(client, lid)
    due(app, first)
    new_jobs = []

    def local_provider(*args):
        # A webhook request and another worker can run while the simulated provider is busy.
        assert client.post(f"/api/followups/{first}/cancel").status_code == 409
        next_id = schedule(client, lid)
        new_jobs.append(next_id)
        due(app, next_id)
        assert run_once(limit=1, sender=lambda *a: pytest.fail("Two in-flight sends for one lead")) == 0
        webhook(
            client,
            monkeypatch,
            {
                "statuses": [
                    {"id": "wamid.early", "status": "read"},
                    {"id": "wamid.early", "status": "delivered"},
                ]
            },
        )
        return "wamid.early", "Synthetic provider acceptance"

    with app.app_context():
        assert run_once(limit=1, sender=local_provider) == 1
        assert run_once(limit=1, sender=lambda *a: pytest.fail("Reminder ceiling exceeded")) == 1
    js = jobs(client)
    assert js[first]["delivery_status"] == "read" and js[first]["cancel_requested"] == 1
    assert js[new_jobs[0]]["status"] == "cancelled"
    assert client.get("/api/automation/health").json["worker"]["healthy"]
    history = client.get(f"/api/leads/{lid}/messages").json["items"]
    assert len(history) == 1
    assert history[0]["delivery_status"] == "read"


def test_uncertain_delivery_requires_evidence_before_reschedule(desk, monkeypatch):
    app, client, lid = desk
    monkeypatch.setenv("WHATSAPP_MODE", "live")
    jid = schedule(client, lid)
    due(app, jid)

    def timeout(*args):
        raise DeliveryError("Test provider did not confirm delivery.")

    with app.app_context():
        assert run_once(sender=timeout) == 1
        assert run_once(sender=timeout) == 0
    assert jobs(client)[jid]["delivery_status"] == "unknown"
    replacement = schedule(client, lid)
    due(app, replacement)
    with app.app_context():
        assert run_once(sender=lambda *a: pytest.fail("Uncertain send repeated")) == 1
    assert jobs(client)[replacement]["status"] == "cancelled"
    assert (
        client.post(
            f"/api/followups/{jid}/reconcile",
            json={"outcome": "delivered", "reason": "Seen in the synthetic test ledger"},
        ).status_code
        == 200
    )
    assert jobs(client)[jid]["delivery_status"] == "delivered"
    assert len(client.get(f"/api/leads/{lid}/messages").json["items"]) == 1


def test_manual_reply_uses_verified_window_idempotency_and_approval(desk, monkeypatch):
    app, client, lid = desk
    monkeypatch.setenv("WHATSAPP_MODE", "live")
    url = f"/api/leads/{lid}/reply"
    body = {"text": "Thank you for the details.", "request_key": "fixture-request-1001"}
    assert client.post(f"/api/leads/{lid}/messages", json={"text": "Call please"}).status_code == 201
    assert client.post(url, json=body).status_code == 409
    event = {"from": "12025550107", "id": "wamid.badtime", "type": "text", "text": {"body": "Hello"}}
    webhook(client, monkeypatch, {"messages": [event]})
    assert client.post(url, json=body).status_code == 409
    event.update(id="wamid.window", timestamp=str(int(datetime.now(timezone.utc).timestamp())))
    webhook(client, monkeypatch, {"messages": [event]})
    change(client, approval_required=True)
    resp = client.post(url, json=body)
    assert resp.status_code == 201, resp.json
    jid = resp.json["id"]
    assert client.post(url, json=body).json["id"] == jid
    sign_as(client, 2)
    assert client.post(f"/api/followups/{jid}/approve").status_code == 403
    sign_as(client, 1)
    assert client.post(f"/api/followups/{jid}/approve").status_code == 200
    with app.app_context():
        assert run_once(sender=lambda phone, body, _: ("wamid.reply", body)) == 1
    assert client.post(url, json=body).json["id"] == jid
    assert len(jobs(client)) == 1


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Please do not contact me", "en"),
        ("مزید پیغامات نہ بھیجیں", "ur"),
        ("Dobara messages mat bhejna", "roman-ur"),
        ("Please stop all messages", "en"),
        ("Do not send me any more messages", "en"),
        ("message bhejna band karo", "roman-ur"),
        ("پیغام بھیجنا بند کریں", "ur"),
    ],
)
def test_multilingual_optout_and_consent_audit(desk, text, language):
    app, client, lid = desk
    jid = schedule(client, lid)
    assert client.post(f"/api/leads/{lid}/messages", json={"text": text}).status_code == 201
    advice = client.get(f"/api/leads/{lid}/insights?language={language}").json
    assert advice["intent"] == "opted out" and advice["draft"] == ""
    assert advice["language"] == language
    assert jobs(client)[jid]["status"] == "cancelled"
    evidence = client.get(f"/api/leads/{lid}/messages").json["consent_history"][0]
    assert (
        evidence["granted"] == 0
        and evidence["created_at"]
        and evidence["source"].startswith("Customer opt-out")
    )


def test_model_unsafe_and_unavailable_fallback_is_localized_and_scoped(desk, monkeypatch):
    app, client, lid = desk
    monkeypatch.setenv("OLLAMA_MODEL", "fictional-test-model")
    unrelated = client.post(
        "/api/leads",
        json={
            "name": "Unrelated Account",
            "email": "two@example.invalid",
            "requirements": "Exclusive project detail not for this lead.",
        },
    ).json["lead"]["id"]
    assert unrelated != lid
    client.post(f"/api/leads/{lid}/messages", json={"text": "Aap ki qeemat kya hai?"})

    def unsafe(req, timeout):
        assert "Exclusive project detail" not in req.data.decode()
        unsafe_result = {
            "summary": "I guarantee a 50% discount.",
            "intent": "interested",
            "topic": "proposal",
        }
        return io.BytesIO(json.dumps({"message": {"content": json.dumps(unsafe_result)}}).encode())

    with patch("urllib.request.urlopen", unsafe):
        info = client.get(f"/api/leads/{lid}/insights?language=auto").json
    assert info["source"] == "Local rules" and info["intent"] == "commercial question"
    assert info["language"] == "roman-ur" and "Tijarati" in info["recommended_action"]
    assert info["human_review"] and "%" not in info["draft"]
    with patch("urllib.request.urlopen", side_effect=OSError("Simulated model outage")):
        info = client.get(f"/api/leads/{lid}/insights?language=ur").json
        assert info["source"] == "Local rules" and "سیلز" in info["summary"]
    change(client, ai_enabled=False)
    with patch("urllib.request.urlopen", side_effect=AssertionError("Disabled model was called")):
        assert client.get(f"/api/leads/{lid}/insights").status_code == 200


def test_rep_cannot_read_another_owner_communication(desk):
    app, client, lid = desk
    jid = schedule(client, lid)
    note = client.post(f"/api/leads/{lid}/messages", json={"text": "What is the next step?"})
    assert note.status_code == 201
    nid = client.get("/api/notifications").json["items"][0]["id"]
    sign_as(client, 2)
    for endpoint in ("messages", "insights"):
        assert client.get(f"/api/leads/{lid}/{endpoint}").status_code == 404
    assert client.get("/api/followups").json["items"] == []
    assert client.get("/api/notifications").json["items"] == []
    assert client.post(f"/api/followups/{jid}/cancel").status_code == 404
    assert client.post(f"/api/notifications/{nid}/read").status_code == 404
    assert client.get("/api/automation/health").status_code == 403
