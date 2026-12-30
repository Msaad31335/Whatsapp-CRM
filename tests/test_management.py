"""Checks for demo isolation and safe first-run production operations."""
import sqlite3

import pytest

import manage
from core import db


@pytest.fixture
def demo_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWAVE_DATA_DIR", str(tmp_path / "data"))
    for name in ("WHATSAPP_MODE", "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN",
                 "WHATSAPP_PHONE_NUMBER_ID", "OLLAMA_MODEL"):
        monkeypatch.setenv(name, "fixture-value")


def test_demo_reopen_retains_edits_and_shows_sample_cohort(demo_settings):
    app = manage.demo_app()
    with app.test_client() as client:
        csrf = client.get("/api/session").json["csrf"]
        headers = {"X-CSRF-Token": csrf}
        signed = client.post("/api/demo", headers=headers)
        assert signed.status_code == 200 and signed.json["user"]["role"] == "admin"
        report = client.get("/api/dashboard").json
        assert report["summary"]["total"] == 72
        assert [week["count"] for week in report["trend"]] == [4, 7, 6, 10, 8, 13, 10, 14]
        assert all(report["stages"].values()) and all(report["categories"].values())
        assert report["summary"]["pending"] and report["summary"]["failed"] and report["summary"]["completed"]
        assert report["agenda"] and report["team"] and report["top"]
        assert client.get("/api/session", headers={"Host": "untrusted.invalid"}).status_code == 400
        headers["X-CSRF-Token"] = signed.json["csrf"]
        assert client.patch("/api/leads/1", json={"name": "Edited name"}, headers=headers).status_code == 200
    reopened = manage.demo_app()
    with reopened.app_context():
        assert db().execute("SELECT name FROM leads WHERE id=1").fetchone()[0] == "Edited name"
        assert db().execute("SELECT count(*) FROM leads").fetchone()[0] == 72
        assert not db().execute("SELECT 1 FROM followups WHERE channel<>'outbox'").fetchone()


def test_demo_rejects_existing_unmarked_db(demo_settings, tmp_path):
    directory = tmp_path / "data"
    directory.mkdir()
    with sqlite3.connect(directory / "demo.sqlite3") as conn:
        conn.execute("CREATE TABLE retained(id INTEGER)")
    with pytest.raises(ValueError, match="unmarked"):
        manage.demo_app()
    with sqlite3.connect(directory / "demo.sqlite3") as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [("retained",)]


def test_admin_bootstrap_and_verified_backup(monkeypatch, tmp_path):
    monkeypatch.setenv("SKYWAVE_DATA_DIR", str(tmp_path / "live"))
    app = manage.production_app()
    monkeypatch.setattr(manage.getpass, "getpass", lambda prompt: "example test password")
    manage.initialize_admin(app, "Operator", "owner@example.test")
    with pytest.raises(ValueError, match="active administrator"):
        manage.initialize_admin(app, "Operator", "other@example.test")
    with app.test_client() as client:
        token = client.get("/api/session").json["csrf"]
        assert client.post("/api/login", json={"email":"owner@example.test", "password":"example test password"},
                           headers={"X-CSRF-Token": token}).status_code == 200
    destination = tmp_path / "backup" / "snapshot.sqlite3"
    manage.backup(app, destination)
    assert destination.exists()
    with pytest.raises(FileExistsError):
        manage.backup(app, destination)
    with sqlite3.connect(destination) as conn:
        assert conn.execute("SELECT name FROM users").fetchone() == ("Operator",)

