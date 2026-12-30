"""Cross-module acceptance checks against actual old and current on-disk workspaces."""

import csv
import io
import sqlite3
from contextlib import closing

import pytest
from openpyxl import load_workbook

import accounts
import automation
import core
import crm
import manage
import migrations
from app import create_app


def legacy(path):
    with closing(sqlite3.connect(path)) as c:
        c.execute("PRAGMA foreign_keys=ON")
        for module in (core, crm, automation):
            module.init_schema(c)
        c.execute(
            "INSERT INTO users VALUES(8,'Existing Rep','legacy@example.test','unused','sales',1,1,'2025-01-01T00:00:00Z')"
        )
        c.execute("""INSERT INTO leads(id,name,email,category,status,score,priority,owner_id)
                    VALUES(12,'Retained customer','retained@example.test','Commercial','Won',49,'Medium',8)""")
        c.execute("""INSERT INTO proposals(id,lead_id,title,amount,sent_at,status) VALUES
                    (24,12,'Retained quote',98765,'2025-05-10T00:00:00Z','Accepted')""")
        c.execute("""INSERT INTO followups(id,lead_id,proposal_id,due_at,channel,status,delivery_status)
                    VALUES(30,12,24,'2025-05-11T00:00:00Z','outbox','completed','local')""")
        c.execute("""INSERT INTO messages(id,lead_id,followup_id,direction,channel,body) VALUES
                  (42,12,30,'outbound','outbox','Existing private conversation')""")
        c.commit()


def test_legacy_upgrade_snapshot_and_restore(tmp_path):
    path = tmp_path / "skywave.sqlite3"
    legacy(path)
    config = {"DATABASE": str(path), "TESTING": True}
    app = create_app(config)
    with app.app_context():
        c = core.db()
        assert c.execute("PRAGMA user_version").fetchone()[0] == migrations.VERSION
        assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert list(c.execute("PRAGMA foreign_key_check")) == []
        assert tuple(
            c.execute("SELECT name,owner_id,won_value,closed_at FROM leads WHERE id=12").fetchone()
        ) == ("Retained customer", 8, None, None)
        p = c.execute("SELECT * FROM proposals WHERE id=24").fetchone()
        assert p["status"] == "Accepted" and p["version"] == 1 and p["number"]
        assert c.execute("SELECT followup_id FROM messages WHERE id=42").fetchone()[0] == 30
        assert c.execute("SELECT proposal_id FROM followups WHERE id=30").fetchone()[0] == 24
    backups = list((tmp_path / "migration-backups").glob("*.sqlite3"))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as b:
        assert b.execute("PRAGMA user_version").fetchone()[0] == 0
        assert (
            b.execute("SELECT body FROM messages WHERE id=42").fetchone()[0]
            == "Existing private conversation"
        )
    create_app(config)
    assert list((tmp_path / "migration-backups").glob("*.sqlite3")) == backups
    saved = tmp_path / "snapshot.sqlite3"
    manage.backup(app, saved)
    restored_dir = tmp_path / "restored"
    manage.check_backup(saved, restored_dir)
    with pytest.raises(ValueError, match="empty"):
        manage.check_backup(saved, restored_dir)
    with create_app({"DATABASE": str(restored_dir / "skywave.sqlite3")}).app_context():
        assert core.db().execute("SELECT number FROM proposals WHERE id=24").fetchone()[0] == p["number"]


def test_failed_upgrade_rolls_back_before_version_is_advanced(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite3"
    legacy(path)

    def interrupted(conn):
        conn.execute("CREATE TABLE rollback_test(id INTEGER)")
        raise RuntimeError("Simulated upgrade interruption")

    monkeypatch.setattr(automation, "migrate_automation", interrupted)
    with pytest.raises(RuntimeError, match="interruption"):
        create_app({"DATABASE": str(path)})
    with closing(sqlite3.connect(path)) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 0
        cols = {r[1] for r in c.execute("PRAGMA table_info(proposals)")}
        assert "version" not in cols
        assert c.execute("SELECT count(*) FROM proposals").fetchone()[0] == 1
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='rollback_test'").fetchone()
    assert len(list((tmp_path / "migration-backups").glob("*.sqlite3"))) == 1


@pytest.fixture
def staff(tmp_path, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "outbox")
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    app = create_app(
        {"DATABASE": str(tmp_path / "business.sqlite3"), "TESTING": True, "SECRET_KEY": "test-policy"}
    )
    with app.app_context():
        for name, role in (
            ("Admin", "admin"),
            ("Manager", "manager"),
            ("First", "sales"),
            ("Second", "sales"),
        ):
            accounts.create_user(name, name.lower() + "@example.test", role, "synthetic-password")
        core.db().commit()

    def client(name):
        c = app.test_client()
        csrf = c.get("/api/session").json["csrf"]
        resp = c.post(
            "/api/login",
            json={"email": name.lower() + "@example.test", "password": "synthetic-password"},
            headers={"X-CSRF-Token": csrf},
        )
        assert resp.status_code == 200
        c.environ_base["HTTP_X_CSRF_TOKEN"] = resp.json["csrf"]
        return c

    return app, client


def test_policy_persistence_roles_and_secret_redaction(staff, monkeypatch):
    app, client = staff
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "PRIVATE-test-marker")
    admin, manager, sales = client("Admin"), client("Manager"), client("First")

    def change(c, patch):
        return c.patch("/api/settings", json={"settings": patch, "reason": "Policy review"})

    monkeypatch.setenv("WHATSAPP_MODE", "LIVE")
    monkeypatch.setenv("WHATSAPP_TEMPLATE_LANGUAGE", "bad-template")
    assert sales.get("/api/preferences").json["mode"] == "live"
    model = admin.get("/api/settings").json["integration"]
    assert model["mode"] == "live" and not model["checks"]["WHATSAPP_TEMPLATE_LANGUAGE"]
    assert not model["configured"] and not model["ready"]
    with app.app_context():
        assert automation._channel() == "whatsapp"
        monkeypatch.setitem(app.config, "DEMO", True)
        assert automation._channel() == "outbox"
        monkeypatch.setitem(app.config, "DEMO", False)
    assert sales.get("/api/settings").status_code == 403
    assert change(manager, {"sales_shared_read": True}).status_code == 403
    assert change(admin, {"timezone": "Imaginary/City"}).status_code == 400
    assert change(admin, {"max_reminders": 5, "sequence_days": [2]}).status_code == 400
    result = change(
        manager, {"general_days": 4, "working_days": [0, 1, 2, 3, 4], "opens": "09:00", "closes": "18:00"}
    )
    assert result.status_code == 200, result.json
    assert result.json["integration"]["checks"]["WHATSAPP_ACCESS_TOKEN"]
    assert b"PRIVATE-test-marker" not in result.data
    assert manager.get("/api/preferences").json["general_days"] == 4
    with create_app({"DATABASE": app.config["DATABASE"]}).app_context():
        from policy import settings

        assert settings()["general_days"] == 4
        rows = core.db().execute("SELECT detail FROM audit_log WHERE action='settings.updated'").fetchall()
        assert len(rows) == 1 and "PRIVATE-test-marker" not in rows[0][0]


def test_business_dates_scoped_metrics_exports_and_response_time(staff):
    app, client = staff
    admin, first, second = client("Admin"), client("First"), client("Second")

    def lead(c, name, email):
        res = c.post("/api/leads", json={"name": name, "email": email, "estimated_value": 105000})
        assert res.status_code == 201, res.json
        return res.json["lead"]["id"]

    a = lead(first, "=Sheet Contact", "a@example.test")
    b = lead(second, "Second Private", "b@example.test")
    with app.app_context():
        c = core.db()
        c.execute(
            """UPDATE leads SET status='Won',initial_contact_at='2026-04-01T09:00:00Z',
                     closed_at='2026-05-31T20:00:00Z',won_value=99000 WHERE id=?""",
            (a,),
        )
        c.execute("UPDATE leads SET created_at='2026-03-31T20:00:00Z'")
        c.executemany(
            """INSERT INTO messages(lead_id,direction,channel,body,created_at)
                  VALUES(?,'inbound','manual','reply',?)""",
            [(a, "2026-04-01T07:00:00Z"), (a, "2026-04-01T11:30:00Z"), (a, "2026-04-02T11:30:00Z")],
        )
        for date in ("2026-04-30T20:00:00Z", "2026-05-02T05:40:00Z"):
            c.execute(
                "INSERT INTO proposals(lead_id,title,amount,sent_at) VALUES(?,'Quote',100000,?)", (a, date)
            )
        c.commit()
    report = first.get("/api/dashboard?from=2026-04-01&to=2026-04-01").json
    assert report["summary"]["total"] == report["summary"]["won"] == 1
    assert report["summary"]["conversion"] == 100 and report["summary"]["confirmed_value"] == 99000
    assert report["summary"]["avg_response_hours"] == pytest.approx(2.5, abs=0.0001)
    assert second.get("/api/dashboard").json["summary"]["confirmed_value"] == 0
    assert [r["id"] for r in first.get("/api/users").json["users"]] == [3]
    assert first.get("/api/reports/records?owner_id=4").json["items"] == []
    prop = first.get("/api/dashboard?basis=proposal&from=2026-05-01&to=2026-05-01").json
    assert prop["summary"]["total"] == prop["summary"]["proposals"] == 1
    query = "?basis=closure&from=2026-06-01&to=2026-06-01"
    actual = admin.get("/api/dashboard" + query).json
    assert actual["summary"]["won"] == 1 and actual["monthly"][-1]["confirmed_value"] == 99000
    records = first.get("/api/reports/records" + query + "&metric=confirmed_value").json
    assert records["total"] == 1 and records["items"][0]["value"] == 99000
    assert first.get("/api/reports/records?metric=won").json["items"][0]["value"] == 99000
    assert first.get(f"/api/leads/{b}").status_code in (403, 404)
    for fmt in ("csv", "xlsx"):
        reply = first.get("/api/reports/export?metric=confirmed_value&format=" + fmt)
        assert reply.status_code == 200
        if fmt == "csv":
            sheet = list(csv.reader(io.StringIO(reply.data.decode("utf-8-sig"))))
        else:
            wb = load_workbook(io.BytesIO(reply.data), read_only=True)
            sheet = list(wb.active.values)
            wb.close()
        assert len(sheet) == 2 and str(sheet[1][1]) == str(a) and sheet[1][2] == "'=Sheet Contact"
        assert list(sheet[0][7:]) == [
            "Category",
            "Priority",
            "Score",
            "Capacity (kW)",
            "Classification confidence",
            "Representative",
        ]
        assert sheet[1][-1] == "First" and sheet[1][7] == records["items"][0]["category"]
    assert (
        admin.patch(
            "/api/settings", json={"settings": {"sales_shared_read": True}, "reason": "Shared desk"}
        ).status_code
        == 200
    )
    assert first.get(f"/api/leads/{b}").status_code == 200
    assert first.patch(f"/api/leads/{b}", json={"name": "Unrelated edit"}).status_code == 403
    assert first.get("/api/dashboard").json["summary"]["total"] == 2


def test_schema_disagreement_rejects_startup_and_health(tmp_path):
    config = {"DATABASE": str(tmp_path / "skywave.sqlite3"), "TESTING": True}
    app = create_app(config)
    client = app.test_client()
    assert client.get("/health").json == {"status": "ok", "schema_version": migrations.VERSION}
    with app.app_context():
        core.db().execute(f"PRAGMA user_version={migrations.VERSION + 1}")
    assert client.get("/health").status_code == 503
    with pytest.raises(ValueError, match="newer"):
        create_app(config)
    with app.app_context():
        core.db().execute(f"PRAGMA user_version={migrations.VERSION}")
        core.db().execute("DELETE FROM schema_migrations")
        core.db().commit()
    assert client.get("/health").status_code == 503
    with pytest.raises(ValueError, match="ledger"):
        create_app(config)


def test_operator_worker_probe_and_restore_commands(tmp_path, monkeypatch, capsys):
    import json

    directory = tmp_path / "company"
    monkeypatch.setenv("SKYWAVE_DATA_DIR", str(directory))
    monkeypatch.setenv("WHATSAPP_MODE", "outbox")
    monkeypatch.setattr(manage, "configure", lambda: None)
    assert manage.main(["worker-health"]) == 1
    assert json.loads(capsys.readouterr().out)["last_poll_at"] is None
    assert manage.main(["worker", "--once"]) == 0
    assert manage.main(["worker-health"]) == 0
    observed = json.loads(capsys.readouterr().out)
    assert observed["healthy"] is True and observed["queue_age_seconds"] == 0
    with manage.production_app().app_context():
        core.db().execute("UPDATE worker_health SET last_poll_at='2000-01-01T00:00:00Z'")
        core.db().commit()
    assert manage.main(["worker-health"]) == 1
    backup = str(tmp_path / "snapshot.sqlite3")
    destination = tmp_path / "restore"
    assert manage.main(["backup", "--output", backup]) == 0
    assert manage.main(["verify-backup", "--input", backup]) == 0
    restore = ["restore", "--input", backup, "--directory", str(destination)]
    assert manage.main(restore) == 0
    assert manage.main(restore) == 1
    assert (destination / "skywave.sqlite3").exists()
