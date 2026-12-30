"""Persistent follow-up queue, conversation history and verified WhatsApp webhooks."""

import hashlib
import hmac
import os
import re
from datetime import datetime, timedelta, timezone

from flask import Blueprint, abort, jsonify, request

from conversation import assess
from core import audit, current_user, db, require_roles
from policy import settings, scope_clause, messaging_mode
from automation_rules import (
    attach_review_holds,
    cancel_context,
    instant,
    migrate_automation as migrate_automation,
    next_open,
    record_consent as record_consent,
    service_window_open,
    utcstamp,
)

bp = Blueprint("automation", __name__)
ROLES = ("admin", "manager", "sales")
NOW = "strftime('%Y-%m-%dT%H:%M:%SZ','now')"


def init_schema(conn):
    conn.executescript(f"""
    CREATE TABLE IF NOT EXISTS followups(
        id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id),
        proposal_id INTEGER REFERENCES proposals(id), due_at TEXT NOT NULL,
        channel TEXT NOT NULL CHECK(channel IN ('outbox','whatsapp')),
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','processing','completed','cancelled','failed')),
        delivery_status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
        retry_at TEXT, claimed_at TEXT, completed_at TEXT, provider_id TEXT UNIQUE,
        body TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT ({NOW})
    );
    CREATE INDEX IF NOT EXISTS followup_queue ON followups(status,due_at,retry_at);
    CREATE INDEX IF NOT EXISTS followup_lead ON followups(lead_id,created_at);
    CREATE UNIQUE INDEX IF NOT EXISTS followup_active_context
        ON followups(lead_id,COALESCE(proposal_id,0)) WHERE status IN ('pending','processing');
    CREATE TABLE IF NOT EXISTS messages(
        id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id),
        followup_id INTEGER REFERENCES followups(id), direction TEXT NOT NULL,
        channel TEXT NOT NULL, body TEXT NOT NULL, provider_id TEXT UNIQUE,
        created_at TEXT NOT NULL DEFAULT ({NOW})
    );
    CREATE INDEX IF NOT EXISTS message_lead ON messages(lead_id,created_at);
    CREATE TABLE IF NOT EXISTS notifications(
        id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id), title TEXT NOT NULL,
        body TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT ({NOW})
    );
    CREATE TABLE IF NOT EXISTS notification_reads(
        notification_id INTEGER NOT NULL REFERENCES notifications(id), user_id INTEGER NOT NULL REFERENCES users(id),
        read_at TEXT NOT NULL DEFAULT ({NOW}), PRIMARY KEY(notification_id,user_id)
    );
    CREATE TABLE IF NOT EXISTS whatsapp_identities(
        provider_user_id TEXT PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id)
    );
    """)


def notify(conn, lead_id, title, body):
    conn.execute("INSERT INTO notifications(lead_id,title,body) VALUES(?,?,?)", (lead_id, title, body))


def _activity(conn, lead_id, kind, detail, user_id=None):
    conn.execute(
        "INSERT INTO activities(lead_id,user_id,kind,detail) VALUES(?,?,?,?)",
        (lead_id, user_id, kind, detail),
    )


def lead_row(lead_id, write=False):
    scope, args = scope_clause("l")
    row = db().execute("SELECT l.* FROM leads l WHERE l.id=? AND " + scope, (lead_id, *args)).fetchone()
    if not row:
        abort(404, "Lead was not found.")
    if write and current_user()["role"] == "sales" and row["owner_id"] != current_user()["id"]:
        abort(403, "Only the assigned representative or a manager may change this lead.")
    return row


def _integer(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[1-9]\d{0,17}", value):
        return int(value)
    abort(400, "Provide a valid record ID.")


def _payload():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        abort(400, "Provide a JSON object.")
    return value


def _due_stamp(value):
    try:
        parsed = (
            value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
        )
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError()
        if parsed <= datetime.now(timezone.utc):
            abort(400, "Choose a follow-up time in the future.")
        return utcstamp(parsed)
    except (AttributeError, OverflowError, TypeError, ValueError):
        abort(400, "Provide a follow-up date and time with a time zone.")


def blocked_reason(conn, lead, proposal_id):
    if lead["do_not_contact"] or not lead["wa_opt_in"]:
        return "WhatsApp follow-ups require recorded customer consent."
    if not re.fullmatch(r"\+[1-9]\d{7,14}", lead["phone"] or ""):
        return "A valid international WhatsApp phone number is required."
    if lead["status"] in ("Won", "Lost"):
        return "Follow-ups are closed for this opportunity."
    if proposal_id is not None:
        row = conn.execute(
            "SELECT status FROM proposals WHERE id=? AND lead_id=?", (proposal_id, lead["id"])
        ).fetchone()
        if not row or row["status"] != "Awaiting response":
            return "Choose an awaiting-response proposal belonging to this lead."
    return None


def cancel_followups(lead_id, reason, proposal_id=None):
    return cancel_context(db(), lead_id, reason, proposal_id, all_contexts=proposal_id is None)


def _channel():
    mode = messaging_mode()
    if mode not in ("outbox", "live"):
        abort(503, "Invalid WhatsApp mode.")
    return "whatsapp" if mode == "live" else "outbox"


def _insert_reminder(lead, due, context_at, proposal_id, cfg):
    conn = db()
    cancel_context(conn, lead["id"], "Replaced by a new schedule", proposal_id)
    cur = conn.execute(
        """INSERT INTO followups(lead_id,proposal_id,due_at,channel,context_at,approval_status,requested_by)
                       VALUES(?,?,?,?,?,?,?)""",
        (
            lead["id"],
            proposal_id,
            utcstamp(next_open(due, cfg)),
            _channel(),
            context_at,
            "pending" if cfg["approval_required"] else "not_required",
            current_user()["id"],
        ),
    )
    attach_review_holds(conn, cur.lastrowid)
    _activity(
        conn,
        lead["id"],
        "followup",
        "Follow-up scheduled for " + utcstamp(next_open(due, cfg)),
        current_user()["id"],
    )
    audit("followup.schedule", f"Scheduled follow-up {cur.lastrowid}", lead["id"])
    return cur.lastrowid


def schedule_followup(lead_id, due_at, proposal_id=None):
    lead = lead_row(_integer(lead_id), write=True)
    proposal_id = _integer(proposal_id) if proposal_id is not None else None
    due = _due_stamp(due_at)
    cfg = settings(db())
    reason = blocked_reason(db(), lead, proposal_id)
    if reason or not cfg["automation_enabled"]:
        abort(400, reason or "Automation is paused.")
    if proposal_id:
        anchor = db().execute("SELECT sent_at FROM proposals WHERE id=?", (proposal_id,)).fetchone()[0]
    else:
        anchor = lead["initial_contact_at"] or lead["created_at"]
    return _insert_reminder(lead, due, anchor, proposal_id, cfg)


def schedule_from_event(lead_id, occurred_at, proposal_id=None, interval=None, custom_at=None):
    """Apply defaults to actual contact/proposal timestamps; preserve ineligible contact events."""
    cfg = settings(db())
    if interval in (0, "0", "none"):
        return {"id": None, "restriction": None}
    explicit = custom_at is not None or interval not in (None, "", "default")
    if custom_at and interval not in (None, "", "custom", "default"):
        abort(400, "Choose an interval or a custom date.")
    try:
        start = instant(occurred_at)
        if custom_at:
            due = instant(custom_at)
        else:
            if explicit and not (
                type(interval) is int or isinstance(interval, str) and interval.isdecimal()
            ):
                raise ValueError()
            days = (
                cfg["proposal_days" if proposal_id else "general_days"] if not explicit else int(interval)
            )
            if not 1 <= days <= 365:
                raise ValueError()
            due = start + timedelta(days=days)
    except (ValueError, TypeError, OverflowError):
        abort(400, "Choose a valid follow-up interval or a date with a time zone.")
    lead = lead_row(lead_id, write=True)
    reason = blocked_reason(db(), lead, proposal_id)
    if not cfg["automation_enabled"]:
        reason = "Automation is paused."
    if due <= start or due <= datetime.now(timezone.utc):
        reason = "Follow-up is already due. Review the timing and choose a future date."
    if reason:
        if proposal_id and explicit:
            abort(400, reason)
        _activity(db(), lead_id, "followup", reason, current_user()["id"])
        return {"id": None, "restriction": reason}
    existing = (
        db()
        .execute(
            """SELECT id FROM followups WHERE lead_id=? AND proposal_id IS ? AND context_at=?
                           AND job_kind='reminder' ORDER BY id LIMIT 1""",
            (lead_id, proposal_id, utcstamp(start)),
        )
        .fetchone()
    )
    if existing:
        return {"id": existing["id"], "restriction": None}
    return {"id": _insert_reminder(lead, due, utcstamp(start), proposal_id, cfg), "restriction": None}


@bp.get("/api/followups")
@require_roles(*ROLES)
def all_followups():
    scope, args = scope_clause("l")
    sql = (
        """SELECT f.*,l.name lead_name, CASE WHEN EXISTS(SELECT 1 FROM automation_holds h WHERE h.followup_id=f.id)
          THEN 'Customer reply requires association' ELSE '' END hold_reason FROM followups f JOIN leads l ON l.id=f.lead_id WHERE """
        + scope
    )
    params = list(args)
    if "lead_id" in request.args:
        lid = _integer(request.args["lead_id"])
        lead_row(lid)
        sql += " AND f.lead_id=?"
        params.append(lid)
    sql += " ORDER BY CASE WHEN f.status IN ('pending','processing') THEN 0 ELSE 1 END,f.due_at,f.id"
    return jsonify(items=[dict(row) for row in db().execute(sql, params)])


@bp.post("/api/followups")
@require_roles(*ROLES)
def add_followup():
    data = _payload()
    job = schedule_followup(data.get("lead_id"), data.get("due_at"), data.get("proposal_id"))
    return jsonify(id=job), 201


@bp.post("/api/followups/<int:job_id>/cancel")
@require_roles(*ROLES)
def cancel_job(job_id):
    row = db().execute("SELECT * FROM followups WHERE id=?", (job_id,)).fetchone()
    if not row:
        abort(404, "Follow-up was not found.")
    lead_row(row["lead_id"], write=True)
    if row["status"] not in ("pending", "processing"):
        abort(409, "This follow-up has already finished.")
    if row["dispatch_at"]:
        abort(409, "This delivery is already in flight. Check the receipt before acting.")
    db().execute(
        "UPDATE followups SET status='cancelled',delivery_status='cancelled',cancel_requested=1,error='Cancelled by staff' WHERE id=?",
        (job_id,),
    )
    _activity(db(), row["lead_id"], "followup", "Scheduled follow-up cancelled", current_user()["id"])
    audit("followup.cancel", f"Cancelled follow-up {job_id}", row["lead_id"])
    return jsonify(id=job_id, status="cancelled")


@bp.get("/api/notifications")
@require_roles(*ROLES)
def notifications():
    scope, args = scope_clause("l")
    rows = db().execute(
        """SELECT n.*,r.read_at,l.name lead_name FROM notifications n
                        JOIN leads l ON l.id=n.lead_id LEFT JOIN notification_reads r
                        ON r.notification_id=n.id AND r.user_id=? WHERE """
        + scope
        + " ORDER BY n.id DESC",
        (current_user()["id"], *args),
    )
    return jsonify(items=[dict(row) for row in rows])


@bp.post("/api/notifications/<int:notification_id>/read")
@require_roles(*ROLES)
def mark_read(notification_id):
    row = db().execute("SELECT lead_id FROM notifications WHERE id=?", (notification_id,)).fetchone()
    if not row:
        abort(404, "Notification was not found.")
    lead_row(row["lead_id"])
    db().execute(
        "INSERT OR IGNORE INTO notification_reads(notification_id,user_id) VALUES(?,?)",
        (notification_id, current_user()["id"]),
    )
    return jsonify(id=notification_id, read=True)


@bp.get("/api/leads/<int:lead_id>/insights")
@require_roles(*ROLES)
def insights(lead_id):
    language = request.args.get("language", "en")
    if language not in ("en", "ur", "roman-ur", "auto"):
        abort(400, "Choose English, Urdu or Roman Urdu.")
    return jsonify(assess(db(), lead_row(lead_id), language))


@bp.get("/api/leads/<int:lead_id>/messages")
@require_roles(*ROLES)
def conversation(lead_id):
    lead_row(lead_id)
    rows = db().execute(
        """SELECT m.*,f.delivery_status FROM messages m
                         LEFT JOIN followups f ON f.id=m.followup_id AND f.lead_id=m.lead_id
                         WHERE m.lead_id=? ORDER BY m.created_at,m.id""",
        (lead_id,),
    )
    evidence = db().execute("SELECT * FROM consent_history WHERE lead_id=? ORDER BY id DESC", (lead_id,))
    return jsonify(
        items=[dict(row) for row in rows],
        consent_history=[dict(row) for row in evidence],
        service_window_open=service_window_open(db(), lead_id, _channel()),
    )


from contact_actions import install_contact_actions, record_inbound

install_contact_actions(bp, lead_row, _payload, _channel)


def _identity(conn, phone, provider_user_id):
    lead = None
    if isinstance(phone, str) and re.fullmatch(r"\+?[1-9]\d{7,14}", phone):
        lead = conn.execute("SELECT id FROM leads WHERE phone=?", ("+" + phone.lstrip("+"),)).fetchone()
    if provider_user_id and (not isinstance(provider_user_id, str) or len(provider_user_id) > 256):
        return None
    if lead and provider_user_id:
        existing = conn.execute(
            "SELECT lead_id FROM whatsapp_identities WHERE provider_user_id=?", (provider_user_id,)
        ).fetchone()
        if existing and existing["lead_id"] != lead["id"]:
            return None
        conn.execute(
            "INSERT OR IGNORE INTO whatsapp_identities(provider_user_id,lead_id) VALUES(?,?)",
            (provider_user_id, lead["id"]),
        )
    if not lead and provider_user_id:
        lead = conn.execute(
            "SELECT lead_id AS id FROM whatsapp_identities WHERE provider_user_id=?", (provider_user_id,)
        ).fetchone()
    return lead


def _delivery_update(conn, item):
    rank = {"accepted": 0, "sent": 1, "failed": 2, "delivered": 3, "read": 4}
    status = item.get("status")
    provider_id = item.get("id")
    if (
        not isinstance(status, str)
        or status not in rank
        or not isinstance(provider_id, str)
        or not 1 <= len(provider_id) <= 512
    ):
        return
    job = conn.execute(
        "SELECT * FROM followups WHERE channel='whatsapp' AND provider_id=?", (provider_id,)
    ).fetchone()
    if not job:
        # A signed receipt may beat the sender's acceptance transaction. Preserve it until reconciliation.
        if conn.execute(
            "SELECT 1 FROM followups WHERE channel='whatsapp' AND status='processing' LIMIT 1"
        ).fetchone():
            prior = conn.execute(
                "SELECT status FROM whatsapp_receipts WHERE provider_id=?", (provider_id,)
            ).fetchone()
            if not prior or rank[status] > rank.get(prior["status"], -1):
                conn.execute(
                    """INSERT INTO whatsapp_receipts VALUES(?,?,?) ON CONFLICT(provider_id)
                             DO UPDATE SET status=excluded.status,received_at=excluded.received_at""",
                    (provider_id, status, utcstamp()),
                )
        return
    if rank[status] <= rank.get(job["delivery_status"], -1):
        return
    failed = status == "failed"
    conn.execute(
        "UPDATE followups SET delivery_status=?,status=?,error=? WHERE id=?",
        (
            status,
            "failed" if failed else "completed",
            "Provider reported delivery failure" if failed else "",
            job["id"],
        ),
    )
    if failed:
        # A definitive failure interrupts the remainder of that reminder series.
        conn.execute(
            """UPDATE followups SET status='cancelled',delivery_status='cancelled',cancel_requested=1,
                     error='Earlier reminder delivery failed' WHERE lead_id=? AND proposal_id IS ?
                     AND context_at=? AND sequence_no>? AND job_kind='reminder' AND status='pending'""",
            (job["lead_id"], job["proposal_id"], job["context_at"], job["sequence_no"]),
        )
        notify(
            conn,
            job["lead_id"],
            "WhatsApp delivery failed",
            "Review the customer number and delivery settings.",
        )
    else:
        _identity(conn, item.get("recipient_id"), item.get("recipient_user_id"))


def _objects(parent, key):
    values = parent.get(key)
    return (value for value in values if isinstance(value, dict)) if isinstance(values, list) else ()


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _apply_webhook(conn, payload):
    if payload.get("object") != "whatsapp_business_account":
        return
    for entry in _objects(payload, "entry"):
        for change in _objects(entry, "changes"):
            value = _mapping(change.get("value"))
            if change.get("field") != "messages" or _mapping(value.get("metadata")).get(
                "phone_number_id"
            ) != os.getenv("WHATSAPP_PHONE_NUMBER_ID"):
                continue
            for status in _objects(value, "statuses"):
                _delivery_update(conn, status)
            for message in _objects(value, "messages"):
                provider_id = message.get("id")
                if not isinstance(provider_id, str) or not 1 <= len(provider_id) <= 512:
                    continue
                lead = _identity(conn, message.get("from"), message.get("from_user_id"))
                if not lead:
                    continue
                trusted_time = True
                try:
                    event_time = datetime.fromtimestamp(int(message["timestamp"]), timezone.utc)
                    if event_time > datetime.now(timezone.utc) or event_time.year < 1970:
                        raise ValueError()
                    received = utcstamp(event_time)
                except (ValueError, KeyError, TypeError, OSError, OverflowError):
                    # Preserve the reply and any opt-out, without granting a service window.
                    received = utcstamp()
                    trusted_time = False
                interactive = _mapping(message.get("interactive"))
                text = (
                    _mapping(message.get("text")).get("body")
                    or _mapping(message.get("button")).get("text")
                    or _mapping(interactive.get("button_reply")).get("title")
                    or _mapping(interactive.get("list_reply")).get("title")
                    or f"[{message.get('type', 'Media')} message received]"
                )
                record_inbound(
                    conn,
                    lead["id"],
                    str(text)[:6000],
                    "whatsapp",
                    received,
                    provider_id,
                    _mapping(message.get("context")).get("id"),
                    window_verified=trusted_time,
                )


@bp.route("/webhooks/whatsapp", methods=["GET", "POST"])
def webhook():
    if request.method == "GET":
        token = os.getenv("WHATSAPP_VERIFY_TOKEN")
        supplied = request.args.get("hub.verify_token", "")
        if (
            token
            and request.args.get("hub.mode") == "subscribe"
            and hmac.compare_digest(token.encode(), supplied.encode())
        ):
            return request.args.get("hub.challenge", ""), 200, {"Content-Type": "text/plain"}
        abort(403, "Verification failed.")
    secret = os.getenv("WHATSAPP_APP_SECRET")
    if not secret or not os.getenv("WHATSAPP_PHONE_NUMBER_ID"):
        abort(503, "WhatsApp webhook configuration is incomplete.")
    expected = "sha256=" + hmac.new(secret.encode(), request.get_data(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), request.headers.get("X-Hub-Signature-256", "").encode()):
        abort(403, "Invalid webhook signature.")
    payload = _payload()
    db().execute("BEGIN IMMEDIATE")
    _apply_webhook(db(), payload)
    return jsonify(received=True)


if __name__ == "__main__":
    from followup_worker import main

    main()
