"""CRM integration checks against real SQLite, Flask routes and the scheduling module."""

import io

import pytest
from flask import Flask
from openpyxl import Workbook

import automation
import core
import crm
from migrations import upgrade


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "outbox")
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="tests", DATABASE=str(tmp_path / "test.sqlite3"))
    core.install_hooks(app)
    app.register_blueprint(crm.bp)
    app.register_blueprint(automation.bp)
    with app.app_context():
        conn = core.db()
        upgrade(conn)
        conn.executemany(
            "INSERT INTO users(id,name,email,role,password_hash,created_at) VALUES(?,?,?,?,?,?)",
            [
                (1, "Manager", "manager@example.test", "manager", "unused", core.now()),
                (2, "Rep", "rep@example.test", "sales", "unused", core.now()),
            ],
        )
        conn.commit()
    with app.test_client() as client:
        with client.session_transaction() as session:
            session.update(uid=1, version=1, csrf="token")
        client.environ_base["HTTP_X_CSRF_TOKEN"] = "token"
        yield client


def test_csv_import_priority_duplicate_and_row_errors(client):
    upload = io.BytesIO(
        b"Customer Name,Company Name,Email,Phone,Capacity (kW),Requirements\n"
        b"Sam,Amir Textile Mill,sam@example.test,03001234567,150,Expansion\n"
        b"Other,,different@example.test,+923001234567,,\n"
        b"Bad,,not-an-address,,,\n"
        b"Ayla,,ayla@example.test,,5,Home\n"
    )
    resp = client.post("/api/import", data={"file": (upload, "marketing.csv")})
    assert resp.status_code == 200, resp.json
    assert (resp.json["imported"], resp.json["duplicates"], resp.json["invalid"]) == (2, 1, 1)
    assert [err["row"] for err in resp.json["errors"]] == [3, 4]
    top, next_lead = client.get("/api/leads").json["leads"]
    assert (top["name"], top["category"], top["priority"], top["phone"]) == (
        "Sam",
        "Industrial",
        "High",
        "+923001234567",
    )
    assert next_lead["category"] == "Residential"
    assert top["wa_opt_in"] == 0
    assert client.patch(f"/api/leads/{top['id']}", json={"priority_override": "Low"}).status_code == 400
    edited = client.patch(
        f"/api/leads/{top['id']}",
        json={"priority_override": "Low", "override_reason": "Paused by customer"},
    )
    assert edited.json["lead"]["priority"] == "Low"
    assert edited.json["lead"]["score"] == top["score"]


def test_excel_upload_and_automatic_reclassification(client):
    buf = io.BytesIO()
    book = Workbook()
    sheet = book.active
    sheet.append(["Name", "Company", "Phone", "Capacity kW", "Customer requirements"])
    sheet.append(["Mira", "", "03011234567", 5, "Home rooftop"])
    book.save(buf)
    buf.seek(0)
    assert client.post("/api/import", data={"file": (buf, "campaign.xlsx")}).json["imported"] == 1
    lead = client.get("/api/leads").json["leads"][0]
    url = f"/api/leads/{lead['id']}"
    result = client.patch(url, json={"requirements": "Equipment for a factory", "capacity_kw": 100})
    assert result.json["lead"]["category"] == "Industrial"
    assert (
        client.patch(
            url, json={"category": "Commercial", "override_reason": "Confirmed customer category"}
        ).json["lead"]["category_source"]
        == "manual"
    )
    result = client.patch(url, json={"requirements": "Now residential"})
    assert result.json["lead"]["category"] == "Commercial"
    result = client.patch(url, json={"category": "", "override_reason": "Use automatic classification"})
    assert result.json["lead"]["category"] == "Residential"


def test_proposal_transaction_and_response_cancellation(client):
    lead = client.post("/api/leads", json={"name": "Nora", "phone": "03021234567", "capacity_kw": 12}).json[
        "lead"
    ]
    lid = lead["id"]
    proposal = {"lead_id": lid, "title": "Roof installation", "amount": 820000, "followup_days": 2}
    assert client.post("/api/proposals", json=proposal).status_code == 400
    assert client.get("/api/proposals").json["proposals"] == []
    assert client.get(f"/api/leads/{lid}").json["lead"]["status"] == "New Lead"
    client.patch(f"/api/leads/{lid}", json={"wa_opt_in": True})
    posted = client.post("/api/proposals", json=proposal)
    assert posted.status_code == 201, posted.json
    pid = posted.json["proposal"]["id"]
    assert client.get(f"/api/leads/{lid}").json["lead"]["status"] == "Proposal Sent"
    assert client.get("/api/followups").json["items"][0]["status"] == "pending"
    assert client.patch(f"/api/proposals/{pid}", json={"status": "Responded"}).status_code == 200
    assert client.get("/api/followups").json["items"][0]["status"] == "cancelled"
    assert any(a["kind"] == "Proposal updated" for a in client.get(f"/api/leads/{lid}").json["activities"])


def test_assignment_permissions_and_override(client):
    lead = client.post("/api/leads", json={"name": "Customer", "email": "one@example.test"}).json["lead"]
    url = f"/api/leads/{lead['id']}"
    with client.session_transaction() as session:
        session["uid"] = 2
    assert client.get(url).status_code == 404
    assert client.patch(url, json={"status": "Won"}).status_code == 404
    assert client.get("/api/leads").json["leads"] == []
    assert (
        client.post(
            "/api/leads", json={"name": "Other", "email": "two@example.test", "priority_override": "High"}
        ).status_code
        == 403
    )
    own = client.post("/api/leads", json={"name": "Other", "email": "two@example.test"})
    assert own.status_code == 201 and own.json["lead"]["owner_id"] == 2
    assert client.patch(f"/api/leads/{own.json['lead']['id']}", json={"owner_id": 1}).status_code == 403
