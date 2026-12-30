"""Durable scheduling policy and queue schema shared by HTTP requests and workers."""

import os
import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from policy import messaging_mode, settings


def utcstamp(value=None):
    return (value or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def instant(value):
    parsed = (
        value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    )
    if parsed.tzinfo is None:
        raise ValueError("A time zone is required.")
    return parsed.astimezone(timezone.utc)


def next_open(value, cfg):
    """Roll forward to the next working instant in the configured IANA time zone."""
    local = instant(value).astimezone(ZoneInfo(cfg["timezone"]))
    minute = local.strftime("%H:%M")
    if local.weekday() in cfg["working_days"] and cfg["opens"] <= minute < cfg["closes"]:
        return instant(value)
    for offset in range(8):
        day = local.date() + timedelta(days=offset)
        if day.weekday() in cfg["working_days"]:
            opens = datetime.combine(day, time.fromisoformat(cfg["opens"]), tzinfo=local.tzinfo)
            if opens > local:
                return opens.astimezone(timezone.utc)
    raise ValueError("No working hours are configured.")


def migrate_automation(conn):
    fields = {
        "followups": {
            "job_kind": "TEXT NOT NULL DEFAULT 'reminder'",
            "context_at": "TEXT",
            "sequence_no": "INTEGER NOT NULL DEFAULT 1",
            "approval_status": "TEXT NOT NULL DEFAULT 'not_required'",
            "approved_by": "INTEGER REFERENCES users(id)",
            "approved_at": "TEXT",
            "dispatch_at": "TEXT",
            "requested_by": "INTEGER REFERENCES users(id)",
            "template_used": "TEXT",
            "request_key": "TEXT",
            "cancel_requested": "INTEGER NOT NULL DEFAULT 0",
        },
        "messages": {
            "proposal_id": "INTEGER REFERENCES proposals(id)",
            "context_kind": "TEXT",
            "recorded_by": "INTEGER REFERENCES users(id)",
            "window_verified": "INTEGER NOT NULL DEFAULT 0",
        },
    }
    for table, columns in fields.items():
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, kind in columns.items():
            if name not in present:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    old_index = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name='followup_active_context'"
    ).fetchone()
    if old_index and "job_kind" not in old_index[0]:
        conn.execute("DROP INDEX followup_active_context")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS followup_active_context ON followups(lead_id,COALESCE(proposal_id,0))
                 WHERE job_kind='reminder' AND status IN ('pending','processing') AND cancel_requested=0""")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS followup_context_count ON followups(lead_id,proposal_id,context_at,status)"
    )
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS outbound_request_key ON followups(requested_by,request_key)
                 WHERE request_key IS NOT NULL""")
    conn.execute("""CREATE TABLE IF NOT EXISTS whatsapp_receipts(provider_id TEXT PRIMARY KEY,
                 status TEXT NOT NULL,received_at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS whatsapp_receipt_age ON whatsapp_receipts(received_at)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS inbound_context ON messages(lead_id,direction,created_at,context_kind)"
    )
    conn.execute("""CREATE TABLE IF NOT EXISTS automation_holds(followup_id INTEGER REFERENCES followups(id),
                 message_id INTEGER REFERENCES messages(id),PRIMARY KEY(followup_id,message_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS consent_history(id INTEGER PRIMARY KEY,lead_id INTEGER NOT NULL REFERENCES leads(id),
                 granted INTEGER NOT NULL,source TEXT NOT NULL,user_id INTEGER REFERENCES users(id),created_at TEXT NOT NULL)""")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS worker_health(id INTEGER PRIMARY KEY CHECK(id=1),last_poll_at TEXT NOT NULL)"""
    )
    conn.execute("""UPDATE followups SET context_at=coalesce(
                 (SELECT sent_at FROM proposals p WHERE p.id=followups.proposal_id),created_at) WHERE context_at IS NULL""")
    # Existing records predate evidence capture. Label their values as migrated.
    conn.execute("""INSERT INTO consent_history(lead_id,granted,source,created_at)
        SELECT l.id,l.wa_opt_in,'Legacy CRM consent state (original source unavailable)',l.updated_at FROM leads l
        WHERE (l.wa_opt_in=1 OR l.do_not_contact=1) AND NOT EXISTS
        (SELECT 1 FROM consent_history h WHERE h.lead_id=l.id)""")


def record_consent(conn, lead_id, granted, source, user_id=None, at=None):
    conn.execute(
        "INSERT INTO consent_history(lead_id,granted,source,user_id,created_at) VALUES(?,?,?,?,?)",
        (lead_id, int(bool(granted)), str(source or "Staff record")[:300], user_id, at or utcstamp()),
    )


def queue_health(conn):
    row = conn.execute("SELECT last_poll_at FROM worker_health WHERE id=1").fetchone()
    now = datetime.now(timezone.utc)
    last = row[0] if row else None
    queue = conn.execute(
        """SELECT count(*) AS n,min(due_at) AS oldest FROM followups WHERE status='pending' AND due_at<=?""",
        (utcstamp(now),),
    ).fetchone()

    def count(where):
        return conn.execute("SELECT count(*) FROM followups WHERE " + where).fetchone()[0]

    return {
        "last_poll_at": last,
        "healthy": bool(last and (now - instant(last)).total_seconds() < 120),
        "queue_age_seconds": max(0, int((now - instant(queue["oldest"])).total_seconds()))
        if queue["oldest"]
        else 0,
        "due": queue["n"],
        "processing": count("status='processing'"),
        "unknown": count("delivery_status='unknown'"),
        "awaiting_approval": count("status='pending' AND approval_status='pending'"),
        "review_holds": count(
            "status='pending' AND EXISTS(SELECT 1 FROM automation_holds h WHERE h.followup_id=followups.id)"
        ),
    }


def integration_status(conn, demo=None):
    cfg = settings(conn)
    mode = messaging_mode(demo)
    required = (
        "WHATSAPP_PHONE_NUMBER_ID",
        "WHATSAPP_ACCESS_TOKEN",
        "WHATSAPP_APP_SECRET",
        "WHATSAPP_VERIFY_TOKEN",
        "WHATSAPP_GRAPH_VERSION",
    )
    missing = [name for name in required if not os.getenv(name, "").strip()]
    for key in ("template_general", "template_proposal"):
        if not re.fullmatch(r"[a-z0-9_]{1,512}", cfg[key] or ""):
            missing.append("WHATSAPP_" + key.upper())
    if os.getenv("WHATSAPP_GRAPH_VERSION") and not re.fullmatch(
        r"v[1-9]\d*\.\d+", os.environ["WHATSAPP_GRAPH_VERSION"]
    ):
        missing.append("WHATSAPP_GRAPH_VERSION")
    if os.getenv("WHATSAPP_PHONE_NUMBER_ID") and not re.fullmatch(
        r"[0-9]+", os.environ["WHATSAPP_PHONE_NUMBER_ID"]
    ):
        missing.append("WHATSAPP_PHONE_NUMBER_ID")
    language = os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "en_US")
    if not re.fullmatch(r"[a-z]{2,3}(?:_[A-Z]{2})?", language):
        missing.append("WHATSAPP_TEMPLATE_LANGUAGE")
        language = ""
    return {
        "mode": mode,
        "ready": mode == "outbox" or (mode == "live" and not missing),
        "missing": missing if mode == "live" else [],
        "template_general": cfg["template_general"],
        "template_proposal": cfg["template_proposal"],
        "language": language,
    }


def service_window_open(conn, lead_id, channel):
    sql = "SELECT MAX(created_at) FROM messages WHERE lead_id=? AND direction='inbound'"
    if channel == "whatsapp":
        sql += " AND channel='whatsapp' AND provider_id IS NOT NULL AND window_verified=1"
    last = conn.execute(sql, (lead_id,)).fetchone()[0]
    now = datetime.now(timezone.utc)
    return bool(last and now - timedelta(hours=24) < instant(last) <= now)


def cancel_context(conn, lead_id, reason, proposal_id=None, all_contexts=False, until=None):
    condition = "lead_id=? AND status IN ('pending','processing')"
    params = [lead_id]
    if not all_contexts:
        condition += " AND proposal_id IS ? AND job_kind='reminder'"
        params.append(proposal_id)
    if until:
        condition += " AND COALESCE(context_at,created_at)<=?"
        params.append(until)
    # In-flight HTTP may already have reached the provider. Preserve its outcome.
    return conn.execute(
        f"""UPDATE followups SET cancel_requested=1,error=?,
        status=CASE WHEN dispatch_at IS NULL THEN 'cancelled' ELSE status END,
        delivery_status=CASE WHEN dispatch_at IS NULL THEN 'cancelled' ELSE delivery_status END WHERE {condition}""",
        [reason, *params],
    ).rowcount


def attach_review_holds(conn, job_id):
    """An unresolved reply follows its eligible context when an employee replaces a schedule."""
    conn.execute(
        """INSERT OR IGNORE INTO automation_holds(followup_id,message_id)
                 SELECT f.id,m.id FROM followups f JOIN messages m ON m.lead_id=f.lead_id
                 WHERE f.id=? AND f.job_kind='reminder' AND m.direction='inbound' AND m.context_kind='ambiguous'
                 AND m.created_at>=coalesce(f.context_at,f.created_at)""",
        (job_id,),
    )


def completed_count(conn, job):
    return conn.execute(
        """SELECT count(*) FROM followups WHERE lead_id=? AND proposal_id IS ?
        AND context_at=? AND job_kind='reminder' AND (status='completed' OR delivery_status='unknown')
        AND id<>?""",
        (job["lead_id"], job["proposal_id"], job["context_at"], job["id"]),
    ).fetchone()[0]


def associated_response(conn, job):
    kind = "proposal" if job["proposal_id"] is not None else "general"
    return conn.execute(
        """SELECT 1 FROM messages WHERE lead_id=? AND direction='inbound'
        AND created_at>=COALESCE(?,?) AND context_kind=? AND proposal_id IS ? LIMIT 1""",
        (job["lead_id"], job["context_at"], job["created_at"], kind, job["proposal_id"]),
    ).fetchone()
