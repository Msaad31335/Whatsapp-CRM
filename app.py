"""SkyWave Energy CRM application factory."""

from datetime import timedelta
import os
from pathlib import Path
import secrets

from flask import Flask, render_template
import automation
import core
import crm
import accounts
import reporting
import policy
from migrations import VERSION, upgrade


def create_app(config=None):
    app = Flask(__name__)
    data_dir = Path(os.environ.get("SKYWAVE_DATA_DIR", Path(__file__).resolve().parent / "instance"))
    app.config.from_mapping(
        DATABASE=str(data_dir / "skywave.sqlite3"),
        DEMO=False,
        SECRET_KEY=os.getenv("SKYWAVE_SECRET_KEY"),
        MAX_CONTENT_LENGTH=8 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("SKYWAVE_HTTPS") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=10),
    )
    hosts = [h.strip() for h in os.getenv("SKYWAVE_TRUSTED_HOSTS", "").split(",") if h.strip()]
    if hosts:
        app.config["TRUSTED_HOSTS"] = list(dict.fromkeys([*hosts, "localhost", "127.0.0.1"]))
    if config:
        app.config.update(config)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    core.install_hooks(app)
    with app.app_context():
        conn = core.db()
        conn.execute("PRAGMA journal_mode=WAL")
        upgrade(conn)
        if not app.config["SECRET_KEY"]:
            if not conn.execute("SELECT 1 FROM app_settings WHERE key='session_key'").fetchone():
                conn.execute(
                    "INSERT OR IGNORE INTO app_settings(key,value) VALUES('session_key',?)",
                    (secrets.token_hex(48),),
                )
            app.secret_key = conn.execute(
                "SELECT value FROM app_settings WHERE key='session_key'"
            ).fetchone()[0]
        conn.commit()
    for module in (accounts, crm, automation, reporting, policy):
        app.register_blueprint(module.bp)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/health")
    def health():
        ledger = (
            core.db()
            .execute("SELECT version FROM schema_migrations WHERE version=?", (VERSION,))
            .fetchone()
        )
        if ledger is None or core.db().execute("PRAGMA user_version").fetchone()[0] != VERSION:
            return {"status": "unavailable"}, 503
        return {"status": "ok", "schema_version": VERSION}

    return app
