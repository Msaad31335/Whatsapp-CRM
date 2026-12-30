"""Associate customer responses and authorize outbound jobs against a single lead."""

import re
from flask import abort, current_app, jsonify

from automation_rules import (
    cancel_context,
    integration_status,
    queue_health,
    record_consent,
    service_window_open,
    utcstamp,
)
from conversation import classify
from core import audit, current_user, db, require_roles
from policy import settings

ROLES = ("admin", "manager", "sales")


def _notify(conn, lead_id, title, body):
    conn.execute("INSERT INTO notifications(lead_id,title,body) VALUES(?,?,?)", (lead_id, title, body))


def _associate(conn, lead_id, message_id, received_at, proposal_id, user_id):
    from crm import record_proposal_status

    kind = "proposal" if proposal_id is not None else "general"
    if proposal_id is not None:
        row = conn.execute(
            "SELECT * FROM proposals WHERE id=? AND lead_id=?", (proposal_id, lead_id)
        ).fetchone()
        if not row or row["sent_at"] > received_at:
            abort(400, "Choose a proposal sent to this customer before their reply.")
        if row["status"] == "Awaiting response":
            record_proposal_status(
                conn,
                proposal_id,
                "Responded",
                "Customer reply associated with this proposal.",
                user_id,
                received_at,
            )
    conn.execute(
        "UPDATE messages SET context_kind=?,proposal_id=? WHERE id=?", (kind, proposal_id, message_id)
    )
    cancel_context(conn, lead_id, "Customer responded", proposal_id, until=received_at)
    conn.execute("DELETE FROM automation_holds WHERE message_id=?", (message_id,))


def record_inbound(
    conn,
    lead_id,
    text,
    channel,
    received_at,
    provider_id=None,
    reply_to=None,
    user_id=None,
    proposal_id=None,
    general=False,
    window_verified=False,
):
    inserted = conn.execute(
        """INSERT INTO messages(lead_id,body,direction,channel,created_at,provider_id,recorded_by,window_verified)
                            VALUES(?,?,'inbound',?,?,?,?,?) ON CONFLICT(provider_id) DO NOTHING""",
        (lead_id, text, channel, received_at, provider_id, user_id, int(window_verified)),
    )
    if not inserted.rowcount:
        return None
    message_id = inserted.lastrowid
    conn.execute(
        """UPDATE leads SET last_response_at=max(coalesce(last_response_at,''),?),
                 updated_at=max(updated_at,?) WHERE id=?""",
        (received_at, utcstamp(), lead_id),
    )
    intent = classify(text)
    if intent == "opted out":
        conn.execute("UPDATE leads SET wa_opt_in=0,do_not_contact=1 WHERE id=?", (lead_id,))
        record_consent(conn, lead_id, False, "Customer opt-out via " + channel, user_id, at=received_at)
        cancel_context(conn, lead_id, "Customer requested no further contact", all_contexts=True)
        conn.execute("UPDATE messages SET context_kind='opt_out' WHERE id=?", (message_id,))
        title = "Customer opted out"
    else:
        if reply_to:
            original = conn.execute(
                "SELECT proposal_id FROM followups WHERE provider_id=? AND lead_id=?", (reply_to, lead_id)
            ).fetchone()
            if original:
                proposal_id = original["proposal_id"]
                general = proposal_id is None
        if proposal_id is None and not general:
            awaiting = conn.execute(
                """SELECT id FROM proposals WHERE lead_id=? AND status='Awaiting response'
                                    AND sent_at<=? ORDER BY id LIMIT 2""",
                (lead_id, received_at),
            ).fetchall()
            active_general = conn.execute(
                """SELECT 1 FROM followups WHERE lead_id=? AND proposal_id IS NULL
                          AND job_kind='reminder' AND status IN ('pending','processing') AND context_at<=?""",
                (lead_id, received_at),
            ).fetchone()
            if len(awaiting) == 1 and not active_general:
                proposal_id = awaiting[0]["id"]
            elif not awaiting:
                general = True
        if proposal_id is not None or general:
            _associate(conn, lead_id, message_id, received_at, proposal_id, user_id)
            title = "Customer reply needs review"
        else:
            conn.execute("UPDATE messages SET context_kind='ambiguous' WHERE id=?", (message_id,))
            conn.execute(
                """INSERT OR IGNORE INTO automation_holds(followup_id,message_id)
                         SELECT id,? FROM followups WHERE lead_id=? AND job_kind='reminder'
                         AND status IN ('pending','processing') AND context_at<=?""",
                (message_id, lead_id, received_at),
            )
            title = "Associate this reply with the correct proposal or general enquiry"
    _notify(conn, lead_id, title, text[:320])
    conn.execute(
        "INSERT INTO activities(lead_id,user_id,kind,detail) VALUES(?,?,?,?)",
        (lead_id, user_id, "reply", title + " · " + intent),
    )
    return message_id


def install_contact_actions(bp, lead_row, payload, channel):
    @bp.post("/api/leads/<int:lead_id>/messages")
    @require_roles(*ROLES)
    def log_reply(lead_id):
        lead_row(lead_id, write=True)
        data = payload()
        text = data.get("text")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 6000:
            abort(400, "Enter a customer reply of 1 to 6,000 characters.")
        pid = data.get("proposal_id")
        if pid is not None and type(pid) is not int:
            abort(400, "Choose a valid proposal.")
        mid = record_inbound(
            db(),
            lead_id,
            text.strip(),
            "manual",
            utcstamp(),
            user_id=current_user()["id"],
            proposal_id=pid,
            general=data.get("context") == "general",
        )
        audit("conversation.reply", "Staff logged a customer reply", lead_id)
        return jsonify(recorded=True, id=mid), 201

    @bp.post("/api/leads/<int:lead_id>/messages/<int:message_id>/associate")
    @require_roles(*ROLES)
    def associate(lead_id, message_id):
        lead_row(lead_id, write=True)
        msg = (
            db()
            .execute("SELECT * FROM messages WHERE id=? AND lead_id=?", (message_id, lead_id))
            .fetchone()
        )
        if not msg:
            abort(404, "Message not found.")
        if msg["context_kind"] != "ambiguous":
            abort(409, "This response already has a context.")
        data = payload()
        pid = data.get("proposal_id")
        if type(pid) is not int and not (pid is None and data.get("context") == "general"):
            abort(400, "Select a proposal or the general enquiry.")
        _associate(db(), lead_id, message_id, msg["created_at"], pid, current_user()["id"])
        audit("conversation.associated", f"Associated customer reply {message_id}", lead_id)
        return jsonify(id=message_id, proposal_id=pid)

    @bp.post("/api/leads/<int:lead_id>/reply")
    @require_roles(*ROLES)
    def manual_reply(lead_id):
        lead = lead_row(lead_id, write=True)
        data = payload()
        text = data.get("text")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4096:
            abort(400, "Enter a response of up to 4,096 characters.")
        key = data.get("request_key")
        if key is not None:
            if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{12,128}", key):
                abort(400, "Choose a valid message request identifier.")
            existing = (
                db()
                .execute(
                    "SELECT id,lead_id,body FROM followups WHERE requested_by=? AND request_key=?",
                    (current_user()["id"], key),
                )
                .fetchone()
            )
            if existing:
                if existing["lead_id"] != lead_id or existing["body"] != text.strip():
                    abort(409, "This request identifier has already been used for a different message.")
                return jsonify(id=existing["id"], queued=True), 200
        destination = channel()
        cfg = settings(db())
        if not cfg["automation_enabled"]:
            abort(409, "Messaging is paused.")
        if not service_window_open(db(), lead_id, destination):
            abort(409, "The 24-hour service window is closed. Schedule an approved template.")
        from automation import blocked_reason

        reason = blocked_reason(db(), lead, None)
        if reason:
            abort(400, reason)
        pid = data.get("proposal_id")
        if pid is not None and (
            type(pid) is not int
            or not db()
            .execute("SELECT 1 FROM proposals WHERE id=? AND lead_id=?", (pid, lead_id))
            .fetchone()
        ):
            abort(400, "Choose a proposal from this lead.")
        if (
            db()
            .execute(
                """SELECT 1 FROM followups WHERE lead_id=? AND job_kind='reply' AND body=?
                        AND delivery_status='unknown'""",
                (lead_id, text.strip()),
            )
            .fetchone()
        ):
            abort(409, "The earlier delivery must be reconciled before repeating this message.")
        duplicate = (
            db()
            .execute(
                """SELECT id FROM followups WHERE lead_id=? AND job_kind='reply' AND body=?
                         AND status IN ('pending','processing')""",
                (lead_id, text.strip()),
            )
            .fetchone()
        )
        if duplicate:
            return jsonify(id=duplicate["id"], queued=True), 200
        cur = db().execute(
            """INSERT INTO followups(lead_id,proposal_id,due_at,channel,job_kind,context_at,body,
                     requested_by,approval_status,request_key) VALUES(?,?,?,?,'reply',?,?,?,?,?)""",
            (
                lead_id,
                pid,
                utcstamp(),
                destination,
                utcstamp(),
                text.strip(),
                current_user()["id"],
                "pending" if cfg["approval_required"] else "not_required",
                key,
            ),
        )
        audit("conversation.outbound_requested", f"Authorized manual reply {cur.lastrowid}", lead_id)
        return jsonify(id=cur.lastrowid, queued=True), 201

    @bp.post("/api/followups/<int:job_id>/approve")
    @require_roles("admin", "manager")
    def approve(job_id):
        row = db().execute("SELECT * FROM followups WHERE id=?", (job_id,)).fetchone()
        if not row:
            abort(404, "Follow-up not found.")
        if row["status"] != "pending" or row["approval_status"] != "pending":
            abort(409, "This job is not waiting for approval.")
        db().execute(
            "UPDATE followups SET approval_status='approved',approved_by=?,approved_at=? WHERE id=?",
            (current_user()["id"], utcstamp(), job_id),
        )
        audit("followup.approve", f"Approved job {job_id}", row["lead_id"])
        return jsonify(id=job_id, approval_status="approved")

    @bp.post("/api/followups/<int:job_id>/reconcile")
    @require_roles("admin", "manager")
    def reconcile(job_id):
        data = payload()
        reason = data.get("reason")
        outcome = data.get("outcome")
        if (
            not isinstance(reason, str)
            or not 3 <= len(reason.strip()) <= 500
            or outcome not in ("delivered", "not_sent")
        ):
            abort(400, "Provide the verified result and the evidence for reconciliation.")
        job = db().execute("SELECT * FROM followups WHERE id=?", (job_id,)).fetchone()
        if not job:
            abort(404, "Follow-up not found.")
        if job["status"] != "failed" or job["delivery_status"] != "unknown":
            abort(409, "Only uncertain deliveries may be reconciled.")
        delivered = outcome == "delivered"
        db().execute(
            "UPDATE followups SET status=?,delivery_status=?,error=?,completed_at=? WHERE id=?",
            (
                "completed" if delivered else "failed",
                outcome,
                reason.strip(),
                utcstamp() if delivered else None,
                job_id,
            ),
        )
        if delivered:
            when = job["dispatch_at"] or job["claimed_at"] or utcstamp()
            db().execute(
                """INSERT INTO messages(lead_id,followup_id,proposal_id,direction,channel,body,created_at)
                      VALUES(?,?,?,'outbound',?,?,?)""",
                (
                    job["lead_id"],
                    job_id,
                    job["proposal_id"],
                    job["channel"],
                    job["body"] or "Template delivery confirmed by staff",
                    when,
                ),
            )
            db().execute(
                "UPDATE leads SET last_outbound_at=max(coalesce(last_outbound_at,''),?) WHERE id=?",
                (when, job["lead_id"]),
            )
        audit("followup.reconcile", f"Job {job_id} {outcome}: {reason.strip()}", job["lead_id"])
        return jsonify(id=job_id, delivery_status=outcome)

    @bp.get("/api/automation/health")
    @require_roles("admin", "manager")
    def health():
        return {
            "worker": queue_health(db()),
            "integration": integration_status(db(), current_app.config.get("DEMO")),
            "automation_enabled": settings(db())["automation_enabled"],
        }
