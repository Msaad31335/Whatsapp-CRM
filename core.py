"""Shared persistence, session checks and transaction boundaries."""

from functools import wraps
import hmac
import secrets
import sqlite3
from datetime import datetime, timezone

from flask import abort, current_app, g, has_request_context, jsonify, request, session
from werkzeug.exceptions import HTTPException


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect():
    conn = sqlite3.connect(current_app.config["DATABASE"], timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def db():
    if "conn" not in g:
        g.conn = connect()
    return g.conn


def current_user():
    if not has_request_context() or "uid" not in session:
        return None
    if "user" not in g:
        row = (
            db()
            .execute(
                "SELECT id,name,email,role,active,version FROM users WHERE id=? AND active=1 AND version=?",
                (session["uid"], session.get("version", 0)),
            )
            .fetchone()
        )
        g.user = dict(row) if row else None
    return g.user


def require_roles(*roles):
    def wrap(fn):
        @wraps(fn)
        def guarded(*args, **kwargs):
            user = current_user()
            if not user:
                abort(401, "Sign in to continue.")
            if user["role"] not in roles:
                abort(403, "Your role does not have access to this action.")
            return fn(*args, **kwargs)

        return guarded

    return wrap


def audit(action, detail="", lead_id=None):
    user = current_user()
    db().execute(
        "INSERT INTO audit_log(user_id,action,detail,lead_id,created_at) VALUES(?,?,?,?,?)",
        (user["id"] if user else None, action, str(detail), lead_id, now()),
    )


def init_schema(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','manager','sales')),
            active INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS audit_log(
            id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),action TEXT NOT NULL,
            detail TEXT NOT NULL,lead_id INTEGER,created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS audit_time ON audit_log(created_at);
        CREATE TABLE IF NOT EXISTS login_attempts(bucket TEXT PRIMARY KEY,count INTEGER NOT NULL,started INTEGER NOT NULL);
    """)


def install_hooks(app):
    @app.before_request
    def access_control():
        if not request.path.startswith("/api/"):
            return
        if request.path not in {"/api/session", "/api/login", "/api/demo"} and not current_user():
            abort(401, "Sign in to your workspace.")
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            token = session.get("csrf", "")
            supplied = request.headers.get("X-CSRF-Token", "")
            if not token or not hmac.compare_digest(str(token).encode(), supplied.encode()):
                abort(403, "Your security token has expired. Reload the page.")
            db().execute("BEGIN IMMEDIATE")
            # Authorization for a write uses account state after competing writes finish.
            if request.path not in {"/api/session", "/api/login", "/api/demo"}:
                g.pop("user", None)
                if not current_user():
                    abort(401, "Your session has been revoked. Sign in again.")

    @app.after_request
    def finish(response):
        if "conn" in g and g.conn.in_transaction:
            if response.status_code < 400 or getattr(g, "persist_auth_failure", False):
                g.conn.commit()
            else:
                g.conn.rollback()
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
        )
        if request.path.startswith("/api/") or request.path == "/":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.teardown_appcontext
    def close_db(error):
        conn = g.pop("conn", None)
        if conn is not None:
            conn.close()

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    @app.errorhandler(500)
    def internal_error(error):
        return jsonify(error="An internal error occurred. Check the server log."), 500


def session_payload():
    user = current_user()
    return {
        "user": {k: user[k] for k in ("id", "name", "email", "role")} if user else None,
        "csrf": session.setdefault("csrf", secrets.token_urlsafe(32)),
        "demo": current_app.config["DEMO"],
    }
