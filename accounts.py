"""Staff identity, authentication and account administration."""
import hashlib
import re
import secrets
import time

from flask import Blueprint, abort, current_app, g, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from core import audit, current_user, db, now, require_roles, session_payload

bp = Blueprint("accounts", __name__)
ROLES = ("admin", "manager", "sales")
DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(24))


def json_body():
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400, "Provide an object with the form fields.")
    return data


def user_values(name, email, role, password):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise ValueError("Enter a name up to 100 characters.")
    if not isinstance(email, str) or len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email.strip()):
        raise ValueError("Enter a valid email address.")
    if role not in ROLES:
        raise ValueError("Choose a valid staff role.")
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise ValueError("Use a password between 12 and 256 characters.")
    return name.strip(), email.strip().lower(), role, generate_password_hash(password)


def create_user(name, email, role, password):
    values = user_values(name, email, role, password)
    if db().execute("SELECT 1 FROM users WHERE email=?", (values[1],)).fetchone():
        raise ValueError("That email is already registered.")
    return db().execute("INSERT INTO users(name,email,role,password_hash,created_at) VALUES(?,?,?,?,?)", (*values, now())).lastrowid


def sign_in(row):
    session.clear()
    session.permanent = True
    session.update(uid=row["id"], version=row["version"])
    g.pop("user", None)
    audit("Signed in")
    return session_payload()


@bp.get("/api/session")
def get_session():
    return session_payload()


@bp.post("/api/demo")
def demo():
    if not current_app.config["DEMO"] or request.remote_addr not in {"127.0.0.1", "::1"}:
        abort(404)
    row = db().execute("SELECT * FROM users WHERE email='demo@skywave.example' AND active=1").fetchone()
    if not row:
        abort(503, "The demo account is unavailable.")
    return sign_in(row)


@bp.post("/api/login")
def login():
    data = json_body()
    email = str(data.get("email", "")).strip().lower()[:255]
    password = data.get("password", "")
    if not isinstance(password, str) or len(password) > 256:
        abort(400, "Invalid password format.")
    cutoff = int(time.time()) - 900
    db().execute("DELETE FROM login_attempts WHERE started<?", (cutoff,))
    # A per-address and a per-account limit also cover unknown accounts.
    buckets = [hashlib.sha256(v.encode()).hexdigest() for v in (f"addr:{request.remote_addr}", f"user:{email}")]
    for bucket, limit in zip(buckets, (50, 10)):
        row = db().execute("SELECT count FROM login_attempts WHERE bucket=?", (bucket,)).fetchone()
        if row and row["count"] >= limit:
            abort(429, "Too many sign-in attempts. Try again in 15 minutes.")
    row = db().execute("SELECT * FROM users WHERE email=? AND active=1", (email,)).fetchone()
    valid = check_password_hash(row["password_hash"] if row else DUMMY_HASH, password)
    if not row or not valid:
        for bucket in buckets:
            db().execute("""INSERT INTO login_attempts VALUES(?,1,?)
                          ON CONFLICT(bucket) DO UPDATE SET count=count+1""", (bucket, int(time.time())))
        g.persist_auth_failure = True
        abort(401, "Email or password is incorrect.")
    db().execute("DELETE FROM login_attempts WHERE bucket=?", (buckets[1],))
    return sign_in(row)


@bp.post("/api/logout")
def logout():
    audit("Signed out")
    session.clear()
    g.pop("user", None)
    return session_payload()


@bp.get("/api/users")
def users():
    fields = "id,name,email,role,active,created_at" if current_user()["role"] == "admin" else "id,name,role,active"
    actor = current_user()
    if actor["role"] == "sales":
        from policy import settings
        if not settings()["sales_shared_read"]:
            return {"users": [dict(db().execute(f"SELECT {fields} FROM users WHERE id=?", (actor["id"],)).fetchone())]}
    return {"users": [dict(x) for x in db().execute(f"SELECT {fields} FROM users ORDER BY active DESC,name")]}


@bp.post("/api/users")
@require_roles("admin")
def add_user():
    data = json_body()
    try:
        uid = create_user(data.get("name"), data.get("email"), data.get("role"), data.get("password"))
    except ValueError as exc:
        abort(400, str(exc))
    audit("Created staff account", f"Staff #{uid}")
    return {"id": uid}, 201


@bp.patch("/api/users/<int:uid>")
@require_roles("admin")
def update_user(uid):
    data = json_body()
    row = db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not row:
        abort(404, "Staff account was not found.")
    role = data.get("role", row["role"])
    active = data.get("active", bool(row["active"]))
    if role not in ROLES or type(active) is not bool:
        abort(400, "Invalid role or account status.")
    if uid == current_user()["id"] and (not active or role != "admin"):
        abort(400, "Use another administrator account to change your own access.")
    pw_hash = row["password_hash"]
    if "password" in data:
        try:
            _, _, _, pw_hash = user_values(row["name"], row["email"], role, data["password"])
        except ValueError as exc:
            abort(400, str(exc))
    db().execute("UPDATE users SET role=?,active=?,password_hash=?,version=version+1 WHERE id=?", (role, active, pw_hash, uid))
    audit("Updated staff access", f"Staff #{uid}")
    if uid == current_user()["id"]:
        session["version"] = row["version"] + 1
    return {"ok": True}


@bp.get("/api/audit")
@require_roles("admin", "manager")
def audit_history():
    rows = db().execute("""SELECT a.*,coalesce(u.name,'System') AS actor FROM audit_log a
                         LEFT JOIN users u ON u.id=a.user_id WHERE a.id<?
                         ORDER BY a.id DESC LIMIT 101""", (request.args.get("before", 2**62, type=int),)).fetchall()
    return {"items": [dict(r) for r in rows[:100]], "more": len(rows) > 100}

