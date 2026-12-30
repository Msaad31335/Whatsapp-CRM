"""Acceptance scenarios for the CRM, ranked intake and proposal documents."""

import csv
import io
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pypdf import PdfWriter

import core
import manage
from app import create_app
from crm import stamp


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def sign_as(app, uid):
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(uid=uid, version=1, csrf="synthetic")
    client.environ_base["HTTP_X_CSRF_TOKEN"] = "synthetic"
    return client


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "outbox")
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only", "DATABASE": str(tmp_path / "crm.db")})
    with app.app_context():
        conn = core.db()
        for role in ("admin", "sales", "manager"):
            conn.execute(
                "INSERT INTO users(name,email,password_hash,role,created_at) VALUES(?,?,?,?,?)",
                (role, role + "@example.invalid", "test-only", role, core.now()),
            )
        conn.commit()
    return sign_as(app, 1), sign_as(app, 2), sign_as(app, 3)


def create(client, name, **data):
    response = client.post("/api/leads", json={"name": name, "email": name + "@example.invalid", **data})
    assert response.status_code == 201, response.json
    return response.json["lead"]


def setting(client, **values):
    result = client.patch("/api/settings", json={"settings": values, "reason": "Synthetic acceptance test"})
    assert result.status_code == 200, result.json


def test_workbook_matches_independent_ranking_key_and_reimports_safely(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWAVE_DATA_DIR", str(tmp_path))
    app = manage.demo_app()
    client = sign_as(app, 1)
    content = (EXAMPLES / "phase1-mixed-leads.xlsx").read_bytes()

    def upload(endpoint):
        result = client.post(endpoint, data={"file": (io.BytesIO(content), "mixed.xlsx")})
        assert result.status_code == 200, result.json
        return result.json

    initial = client.get("/api/dashboard").json["summary"]["total"]
    preview = upload("/api/import/preview")
    assert preview["header_row"] == 2 and preview["valid"] == 20
    assert client.get("/api/dashboard").json["summary"]["total"] == initial
    assert Counter(row["category"] for row in preview["rows"]) == {
        "Industrial": 5,
        "Commercial": 5,
        "Residential": 5,
        "Small business": 5,
    }
    assert upload("/api/import")["imported"] == 20
    assert upload("/api/import")["duplicates"] == 20
    assert client.get("/api/dashboard").json["summary"]["total"] == initial + 20
    leads = client.get("/api/leads?q=acceptance-").json["leads"]
    with (EXAMPLES / "phase1-expected-ranking.csv").open(encoding="utf-8-sig") as f:
        expected = list(csv.DictReader(f))
    assert len(leads) == len(expected) == 20
    for lead, answer in zip(leads, expected):
        assert lead["name"] == answer["name"]
        assert lead["category"] == answer["category"]
        assert lead["score"] == int(answer["score"])
        assert lead["priority"] == answer["priority"]
        assert lead["classification_confidence"] == answer["confidence"]
        assert lead["category_source"] == "automatic" and not lead["wa_opt_in"]


def test_mapped_preview_history_and_authorized_rejection_export(desk):
    admin, sales, _ = desk
    payload = (
        b"Campaign for January\nPerson,Mailbox,Power,WhatsApp consent,Phone\n"
        b"Mona,MONA@example.test,4,yes,03001234567\n"
        b"=Formula,dup@example.test,6,yes,+923001234567\n"
        b"Second,mona@example.test,6,yes,\n"
        b",bad@example.test,12,yes,\nMissing,,,yes,\n"
        b"Invalid,bad@address,-12,yes,\nPower,power@example.test,-2,yes,\n"
    )
    mapping = {"name": 0, "email": 1, "capacity_kw": 2, "phone": 4}

    def upload(endpoint, mapping):
        return admin.post(
            endpoint,
            data={
                "file": (io.BytesIO(payload), "desk.csv"),
                "mapping": json.dumps(mapping),
                "header_row": "2",
            },
        )

    assert upload("/api/import", {**mapping, "wa_opt_in": 3}).status_code == 400
    assert upload("/api/import", {"name": 0}).status_code == 400
    assert upload("/api/import", {"name": 0, "email": 0}).status_code == 400
    p = upload("/api/import/preview", mapping).json
    assert (p["valid"], p["duplicates"], p["invalid"]) == (1, 2, 4)
    assert not admin.get("/api/leads").json["leads"]
    assert not admin.get("/api/import/history").json["imports"]
    response = upload("/api/import", mapping).json
    assert (response["imported"], response["duplicates"], response["invalid"]) == (1, 2, 4)
    (lead,) = admin.get("/api/leads").json["leads"]
    assert (
        lead["phone"] == "+923001234567" and lead["email"] == "mona@example.test" and not lead["wa_opt_in"]
    )
    batch = admin.get("/api/import/history").json["imports"][0]
    path = f"/api/import/{batch['id']}/rejected.csv"
    assert sales.get("/api/import/history").json["imports"] == []
    assert sales.get(path).status_code == 404
    rows = list(csv.reader(io.StringIO(admin.get(path).data.decode("utf-8-sig"))))
    assert len(rows) == 7
    assert rows[1][2] == "'=Formula" and rows[1][-1].startswith("'+")
    assert [int(r[0]) for r in rows[1:]] == list(range(4, 10))


def test_strict_ranking_override_and_report_use_same_order(desk):
    admin, sales, manager = desk
    home = create(
        sales,
        "Home",
        category="Residential",
        capacity_kw=500,
        estimated_value=50000000,
        monthly_kwh=70000,
        requirements="urgent tender",
    )
    commercial = create(admin, "Office", category="Commercial")
    industrial = create(admin, "Mill", category="Industrial")
    shop = create(admin, "Shop", category="Small business", capacity_kw=500)
    assert home["score"] > max(commercial["score"], industrial["score"])

    def check_order(expected):
        ids = [x["id"] for x in expected]
        assert [x["id"] for x in admin.get("/api/leads").json["leads"]] == ids
        assert [x["id"] for x in admin.get("/api/dashboard").json["top"]] == ids
        assert [x["id"] for x in admin.get("/api/reports/records?metric=open").json["items"]] == ids

    check_order([industrial, commercial, home, shop])
    url = f"/api/leads/{home['id']}"
    assert sales.patch(url, json={"rank_tier_override": 1, "override_reason": "test"}).status_code == 403
    assert manager.patch(url, json={"rank_tier_override": 1}).status_code == 400
    assert (
        manager.patch(url, json={"rank_tier_override": 1, "override_reason": "Urgent referral"}).status_code
        == 200
    )
    check_order([home, industrial, commercial, shop])
    assert (
        manager.patch(
            url, json={"rank_tier_override": None, "override_reason": "Remove referral"}
        ).status_code
        == 200
    )
    check_order([industrial, commercial, home, shop])
    setting(admin, ranking_mode="opportunity")
    check_order([home, shop, industrial, commercial])
    setting(admin, ranking_mode="manual")
    assert (
        manager.patch(
            f"/api/leads/{shop['id']}", json={"priority_override": "High", "override_reason": "Site ready"}
        ).status_code
        == 200
    )
    check_order([shop, industrial, commercial, home])
    assert any(
        r["action"] == "lead.ranking_override" and "Urgent referral" in r["detail"]
        for r in manager.get("/api/audit").json["items"]
    )


def test_classification_review_recalculation_and_explicit_override(desk):
    admin, sales, _ = desk
    provisional = create(sales, "Evidence", business_type="bakery hotel")
    path = f"/api/leads/{provisional['id']}"
    assert provisional["classification_confidence"] == "Low"
    assert "Competing" in provisional["classification_reason"]
    assert [r["id"] for r in sales.get("/api/leads?review=1").json["leads"]] == [provisional["id"]]
    changed = sales.patch(path, json={"business_type": "sawmill"}).json["lead"]
    assert changed["classification_confidence"] == "Low"
    config = admin.get("/api/settings").json["settings"]
    rules = config["classification_rules"]
    rules["Industrial"]["keywords"].append("sawmill")
    setting(admin, classification_rules=rules)
    current = sales.get(path).json["lead"]
    assert current["category"] == "Industrial" and "sawmill" in current["classification_reason"]
    assert not sales.get("/api/leads?review=1").json["leads"]
    assert (
        admin.patch(path, json={"category": "Commercial", "override_reason": "Commercial site"}).status_code
        == 200
    )
    setting(admin, scoring_weights={**config["scoring_weights"], "category": 2})
    manual = sales.get(path).json["lead"]
    assert (
        manual["category_source"] == "manual"
        and manual["category"] == "Commercial"
        and manual["score"] == 70
    )
    assert (
        admin.patch(path, json={"category": "", "override_reason": "New evidence"}).json["lead"]["category"]
        == "Industrial"
    )
    assert sum(r["action"] == "lead.reclassified" for r in admin.get("/api/audit").json["items"]) >= 3


def test_stages_enforce_closure_reason_and_authorized_reopening(desk):
    admin, sales, manager = desk
    setting(admin, stage_transition_mode="sequential")
    lead = create(sales, "Pipeline", phone="+12125550143", wa_opt_in=True)
    url = f"/api/leads/{lead['id']}"
    assert sales.patch(url, json={"status": "Negotiation"}).status_code == 409
    assert sales.patch(url, json={"status": "Lost"}).status_code == 400
    assert sales.post(url + "/contact", json={"contact_at": core.now()}).status_code == 201
    assert sales.patch(url, json={"status": "Lost", "lost_reason": "Project postponed"}).status_code == 200
    assert sales.get("/api/followups").json["items"][0]["status"] == "cancelled"
    assert (
        sales.patch(url, json={"status": "Negotiation", "reopen_reason": "Call received"}).status_code
        == 403
    )
    assert manager.patch(url, json={"status": "Negotiation"}).status_code == 400
    assert (
        manager.patch(url, json={"status": "Negotiation", "reopen_reason": "Budget approved"}).status_code
        == 200
    )
    assert sales.patch(url, json={"status": "Won"}).status_code == 400
    assert sales.patch(url, json={"status": "Won", "won_value": 800000}).status_code == 200
    detail = sales.get(url).json
    assert detail["lead"]["closed_at"] and detail["lead"]["won_value"] == 800000
    assert [r["to_stage"] for r in reversed(detail["stage_history"])] == [
        "New Lead",
        "Contacted",
        "Lost",
        "Negotiation",
        "Won",
    ]
    assert detail["stage_history"][1]["reason"] == "Budget approved"
    assert detail["stage_history"][2]["lost_reason"] == "Project postponed"
    assert (
        manager.patch(
            url, json={"status": "Contacted", "reopen_reason": "Customer changed scope"}
        ).status_code
        == 200
    )
    reopened = manager.get(url).json
    assert reopened["lead"]["won_value"] is None and reopened["lead"]["closed_at"] is None
    assert reopened["stage_history"][1]["won_value"] == 800000


def test_general_contact_no_consent_custom_time_and_disabled_followup(desk):
    admin, _, _ = desk
    instant = datetime.now(timezone.utc).replace(microsecond=0)
    contact = stamp(instant - timedelta(hours=4))
    email_only = create(admin, "Email")
    skipped = admin.post(f"/api/leads/{email_only['id']}/contact", json={"contact_at": contact})
    assert skipped.status_code == 201 and skipped.json["lead"]["initial_contact_at"] == contact
    assert skipped.json["scheduling"]["restriction"] and not skipped.json["lead"]["wa_opt_in"]
    opted = create(admin, "Opted", phone="+12125550132", wa_opt_in=True)
    result = admin.post(
        f"/api/leads/{opted['id']}/contact", json={"contact_at": contact, "followup_days": "none"}
    )
    assert result.status_code == 201 and not result.json["scheduling"]["id"]
    assert not admin.get("/api/followups").json["items"]
    custom = create(admin, "Custom", phone="+12125550142", wa_opt_in=True)
    local = (instant + timedelta(hours=6)).astimezone(ZoneInfo("Asia/Karachi")).isoformat()
    result = admin.post(
        f"/api/leads/{custom['id']}/contact", json={"contact_at": contact, "followup_at": local}
    )
    assert result.status_code == 201
    assert result.json["lead"]["next_activity_at"] == stamp(instant + timedelta(hours=6))


def test_revision_preserves_files_and_only_cancels_related_jobs(desk):
    admin, sales, _ = desk
    lead = create(admin, "Proposal", phone="+12125550199", wa_opt_in=True)
    sent = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=6)
    url = f"/api/leads/{lead['id']}"
    assert (
        admin.post(url + "/contact", json={"contact_at": stamp(sent - timedelta(hours=2))}).status_code
        == 201
    )
    fields = {
        "lead_id": lead["id"],
        "title": "PV installation",
        "amount": 820000,
        "sent_at": stamp(sent),
        "installation_requirements": "Pitched rooftop",
        "sending_channel": "Email",
        "equipment": "Inverter",
    }
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    pdf = io.BytesIO()
    writer.write(pdf)
    content = pdf.getvalue()
    response = admin.post(
        "/api/proposals", data={"data": json.dumps(fields), "file": (io.BytesIO(content), "quote.pdf")}
    )
    assert response.status_code == 201, response.json
    original = response.json["proposal"]
    assert original["number"] and original["sent_by"] == 1 and original["has_pdf"]
    pdf_url = f"/api/proposals/{original['id']}/pdf"
    preview = admin.get(pdf_url)
    assert preview.data == content and preview.headers["Content-Disposition"].startswith("inline")
    assert preview.headers["Content-Security-Policy"].startswith("sandbox")
    assert admin.get(pdf_url + "?download=1").headers["Content-Disposition"].startswith("attachment")
    assert sales.get(pdf_url).status_code == 404
    assert sales.get(pdf_url + "?download=1").status_code == 404
    assert sales.get("/api/proposals").json["proposals"] == []
    other = admin.post("/api/proposals", json={**fields, "title": "Carport"}).json["proposal"]
    revision = admin.post(
        "/api/proposals", json={**fields, "revision_of": original["id"], "amount": 795000}
    ).json["proposal"]
    assert revision["version"] == 2 and revision["number"] != original["number"]
    assert admin.post("/api/proposals", json={**fields, "revision_of": original["id"]}).status_code == 409
    assert admin.patch(f"/api/proposals/{original['id']}", json={"status": "Accepted"}).status_code == 409
    jobs = {j["proposal_id"]: j for j in admin.get("/api/followups").json["items"]}
    assert (
        jobs[None]["status"] == jobs[revision["id"]]["status"] == jobs[other["id"]]["status"] == "pending"
    )
    assert jobs[original["id"]]["status"] == "cancelled"
    assert jobs[revision["id"]]["due_at"] == stamp(sent + timedelta(days=3))
    assert admin.get(pdf_url).data == content
    assert admin.patch(f"/api/proposals/{revision['id']}", json={"status": "Accepted"}).status_code == 200
    detail = admin.get(url).json
    statuses = {r["to_status"] for r in detail["proposal_history"]}
    assert {"Accepted", "Awaiting response", "Superseded"} <= statuses
    assert detail["lead"]["last_response_at"]


def test_invalid_document_and_ineligible_revision_leave_original_intact(desk):
    admin, _, _ = desk
    lead = create(admin, "Document", phone="+12125550155", wa_opt_in=True)
    fields = {"lead_id": lead["id"], "title": "Main", "amount": 770000}
    original = admin.post("/api/proposals", json=fields).json["proposal"]
    fields["revision_of"] = original["id"]
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("synthetic")
    pdf = io.BytesIO()
    writer.write(pdf)
    for content in (b"unrecognized", b"%PDF-1.4\n%%EOF", pdf.getvalue()):
        result = admin.post(
            "/api/proposals", data={"data": json.dumps(fields), "file": (io.BytesIO(content), "quote.pdf")}
        )
        assert result.status_code == 400
    invalid = admin.post("/api/proposals", json={**fields, "followup_at": "2001-01-01T00:00:00Z"})
    assert invalid.status_code == 400
    (only,) = admin.get("/api/proposals").json["proposals"]
    assert only["id"] == original["id"] and only["status"] == "Awaiting response"
    (active,) = admin.get("/api/followups").json["items"]
    assert active["proposal_id"] == original["id"] and active["status"] == "pending"


def test_new_destination_invalidates_wa_window_and_requires_new_consent(desk):
    from automation_rules import service_window_open
    from contact_actions import record_inbound

    admin, _, _ = desk
    lead = create(admin, "Destination", phone="+12125550104", wa_opt_in=True)
    url = f"/api/leads/{lead['id']}"
    with admin.application.app_context():
        conn = core.db()
        record_inbound(
            conn, lead["id"], "Received", "whatsapp", core.now(), "test-inbound", window_verified=True
        )
        conn.commit()
        assert service_window_open(conn, lead["id"], "whatsapp")
    assert admin.patch(url, json={"phone": "+1 (212) 555-0104"}).json["lead"]["wa_opt_in"]
    with admin.application.app_context():
        assert service_window_open(core.db(), lead["id"], "whatsapp")
    result = admin.patch(url, json={"phone": "+12125550105", "wa_opt_in": True, "consent_source": " "})
    assert result.status_code == 200 and not result.json["lead"]["wa_opt_in"]
    with admin.application.app_context():
        assert not service_window_open(core.db(), lead["id"], "whatsapp")
        assert (
            core.db().execute("SELECT body FROM messages WHERE provider_id='test-inbound'").fetchone()[0]
            == "Received"
        )
    result = admin.patch(
        url, json={"phone": "+12125550106", "wa_opt_in": True, "consent_source": "New written permission"}
    )
    assert result.status_code == 200 and result.json["lead"]["wa_opt_in"]
    result = admin.patch(url, json={"phone": ""})
    assert result.status_code == 200 and not result.json["lead"]["wa_opt_in"]


def test_stale_edit_cannot_reverse_an_opt_out_without_customer_authorization(desk):
    from contact_actions import record_inbound

    admin, _, _ = desk
    lead = create(admin, "Optout", phone="+12125550108", wa_opt_in=True)
    url = f"/api/leads/{lead['id']}"
    form = {"company": "Updated site", "wa_opt_in": True, "do_not_contact": False}
    with admin.application.app_context():
        conn = core.db()
        record_inbound(conn, lead["id"], "STOP", "whatsapp", core.now(), "optout", window_verified=True)
        conn.commit()
    assert admin.patch(url, json=form).status_code == 409
    denied = admin.get(url).json["lead"]
    assert denied["do_not_contact"] and not denied["wa_opt_in"]
    assert not denied["company"]
    renewed = admin.patch(url, json={**form, "consent_source": "Signed request to resume updates"}).json[
        "lead"
    ]
    assert not renewed["do_not_contact"] and renewed["wa_opt_in"]
    with admin.application.app_context():
        events = (
            core.db()
            .execute(
                "SELECT granted,source FROM consent_history WHERE lead_id=? ORDER BY id", (lead["id"],)
            )
            .fetchall()
        )
        assert [row["granted"] for row in events] == [1, 0, 1]
        assert events[-1]["source"] == "Signed request to resume updates"
