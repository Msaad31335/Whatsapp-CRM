"""Claim eligible work durably, release the writer lock for I/O, then reconcile."""

import argparse
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from contextlib import closing
from datetime import datetime, timedelta, timezone

from flask import current_app
from automation import _activity, blocked_reason, notify, _delivery_update
from automation_rules import (
    associated_response,
    attach_review_holds,
    completed_count,
    next_open,
    service_window_open,
    utcstamp,
)
from conversation import greeting
from core import connect
from policy import settings, messaging_mode

log = logging.getLogger(__name__)


class DeliveryError(Exception):
    def __init__(self, reason, retryable=False, uncertain=True):
        super().__init__(reason)
        self.retryable = retryable
        self.uncertain = uncertain and not retryable


def _send(payload):
    keys = (
        "WHATSAPP_PHONE_NUMBER_ID",
        "WHATSAPP_GRAPH_VERSION",
        "WHATSAPP_ACCESS_TOKEN",
        "WHATSAPP_APP_SECRET",
        "WHATSAPP_VERIFY_TOKEN",
    )
    if messaging_mode() != "live":
        raise DeliveryError("Live messaging is disabled.", uncertain=False)
    if not all(os.getenv(k, "").strip() for k in keys):
        raise DeliveryError("WhatsApp configuration is incomplete.", uncertain=False)
    version = os.environ["WHATSAPP_GRAPH_VERSION"]
    number = os.environ["WHATSAPP_PHONE_NUMBER_ID"]
    if not re.fullmatch(r"v[1-9]\d*\.\d+", version) or not re.fullmatch(r"[0-9]+", number):
        raise DeliveryError("Check the configured Graph version and number ID.", uncertain=False)
    req = urllib.request.Request(
        f"https://graph.facebook.com/{version}/{number}/messages",
        json.dumps(payload).encode(),
        {
            "Authorization": "Bearer " + os.environ["WHATSAPP_ACCESS_TOKEN"],
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as res:
            provider_id = json.loads(res.read(65536))["messages"][0]["id"]
            if not isinstance(provider_id, str) or not provider_id:
                raise ValueError()
            return provider_id
    except urllib.error.HTTPError as exc:
        raise DeliveryError(
            f"WhatsApp returned HTTP {exc.code}.",
            retryable=exc.code == 429,
            uncertain=exc.code >= 500 or exc.code == 408,
        ) from None
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        raise DeliveryError(
            "Delivery could not be confirmed. Check WhatsApp before rescheduling."
        ) from None


def send_template(phone, name, proposal, template=None):
    template = template or os.getenv(
        "WHATSAPP_TEMPLATE_PROPOSAL" if proposal else "WHATSAPP_TEMPLATE_GENERAL", ""
    )
    language = os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "en_US")
    if not re.fullmatch(r"[a-z0-9_]{1,512}", template) or not re.fullmatch(
        r"[a-z]{2,3}(?:_[A-Z]{2})?", language
    ):
        raise DeliveryError("Select a valid approved template and language.", uncertain=False)
    if not name or name != greeting(name):
        raise DeliveryError("Invalid template name parameter.", uncertain=False)
    payload = {
        "messaging_product": "whatsapp",
        "to": phone.lstrip("+"),
        "type": "template",
        "template": {
            "name": template,
            "language": {"code": language},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": name}]}],
        },
    }
    return _send(payload), f"WhatsApp template {template} ({language}), recipient name: {name}"


def _log(event, job_id, status):
    log.info(json.dumps({"event": event, "job_id": job_id, "status": status}, separators=(",", ":")))


def _prepare(conn):
    now = datetime.now(timezone.utc)
    stamp = utcstamp(now)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """INSERT INTO worker_health(id,last_poll_at) VALUES(1,?)
                     ON CONFLICT(id) DO UPDATE SET last_poll_at=excluded.last_poll_at""",
            (stamp,),
        )
        conn.execute(
            "DELETE FROM whatsapp_receipts WHERE received_at<?", (utcstamp(now - timedelta(days=1)),)
        )
        stale = utcstamp(now - timedelta(minutes=10))
        jobs = conn.execute(
            "SELECT id,lead_id FROM followups WHERE status='processing' AND claimed_at<=?", (stale,)
        ).fetchall()
        for job in jobs:
            reason = "Worker interrupted. Verify delivery before rescheduling."
            conn.execute(
                "UPDATE followups SET status='failed',delivery_status='unknown',error=? WHERE id=?",
                (reason, job["id"]),
            )
            notify(conn, job["lead_id"], "Follow-up needs review", reason)
            _activity(conn, job["lead_id"], "followup", reason)
            _log("worker.recover", job["id"], "unknown")
        cfg = settings(conn)
        if not cfg["automation_enabled"]:
            return None
        if cfg["approval_required"]:
            conn.execute(
                "UPDATE followups SET approval_status='pending' WHERE status='pending' AND approval_status='not_required'"
            )
        row = conn.execute(
            """SELECT * FROM followups f WHERE status='pending' AND due_at<=? AND (retry_at IS NULL OR retry_at<=?)
            AND approval_status<>'pending' AND cancel_requested=0
            AND NOT EXISTS(SELECT 1 FROM followups other WHERE other.lead_id=f.lead_id AND other.status='processing')
            AND NOT EXISTS(SELECT 1 FROM automation_holds h WHERE h.followup_id=f.id)
            ORDER BY due_at,id LIMIT 1""",
            (stamp, stamp),
        ).fetchone()
        if not row:
            return None
        job = dict(row)
        lead = conn.execute("SELECT * FROM leads WHERE id=?", (job["lead_id"],)).fetchone()
        is_reply = job["job_kind"] == "reply"
        reason = blocked_reason(conn, lead, None if is_reply else job["proposal_id"])
        if not reason and is_reply:
            # A delayed free-form reply still requires an active, authorized author.
            author = conn.execute(
                "SELECT role,active FROM users WHERE id=?", (job["requested_by"],)
            ).fetchone()
            if (
                not author
                or not author["active"]
                or (author["role"] == "sales" and job["requested_by"] != lead["owner_id"])
            ):
                reason = "The message author no longer has permission to contact this lead."
        if not reason and is_reply and not service_window_open(conn, lead["id"], job["channel"]):
            reason = "The customer service window expired before dispatch."
        if not reason and not is_reply:
            if completed_count(conn, job) >= cfg["max_reminders"]:
                reason = "Maximum reminders reached."
            elif associated_response(conn, job):
                reason = "A customer response already exists for this context."
            elif conn.execute(
                """SELECT 1 FROM followups WHERE lead_id=? AND proposal_id IS ? AND job_kind='reminder'
                    AND delivery_status='unknown' LIMIT 1""",
                (lead["id"], job["proposal_id"]),
            ).fetchone():
                reason = "An earlier delivery is uncertain and requires reconciliation."
        if reason:
            conn.execute(
                "UPDATE followups SET status='cancelled',delivery_status='cancelled',error=? WHERE id=?",
                (reason, job["id"]),
            )
            _activity(conn, lead["id"], "followup", reason)
            return False
        if cfg["approval_required"] and job["approval_status"] == "approved":
            approver = conn.execute(
                "SELECT active,role FROM users WHERE id=?", (job["approved_by"],)
            ).fetchone()
            if not approver or not approver["active"] or approver["role"] not in ("admin", "manager"):
                conn.execute(
                    "UPDATE followups SET approval_status='pending',approved_by=NULL,approved_at=NULL WHERE id=?",
                    (job["id"],),
                )
                return False
        allowed = next_open(now, cfg)
        if allowed > now:
            conn.execute(
                "UPDATE followups SET due_at=?,retry_at=NULL WHERE id=?", (utcstamp(allowed), job["id"])
            )
            return False
        template = cfg["template_proposal" if job["proposal_id"] else "template_general"]
        conn.execute(
            """UPDATE followups SET status='processing',attempts=attempts+1,claimed_at=?,dispatch_at=?,
                         template_used=? WHERE id=?""",
            (stamp, stamp, template if not is_reply else None, job["id"]),
        )
        job.update(
            phone=lead["phone"],
            first=greeting(lead["name"]),
            template=template,
            attempts=job["attempts"] + 1,
        )
        _log("worker.claim", job["id"], "processing")
        return job


def _outbound(job, sender=None):
    if current_app.config.get("DEMO") and job["channel"] != "outbox":
        raise DeliveryError("Demo mode allows only the local outbox.", uncertain=False)
    is_reply = job["job_kind"] == "reply"
    if job["channel"] == "outbox":
        topic = "solar proposal" if job["proposal_id"] else "solar installation enquiry"
        body = (
            job["body"]
            if is_reply
            else (
                f"Hello {job['first']}, this is SkyWave Energy following up on your {topic}. Would you like to discuss the next steps?"
            )
        )
        return None, body
    if is_reply:
        if sender:
            return sender(job["phone"], job["body"], False)
        payload = {
            "messaging_product": "whatsapp",
            "to": job["phone"].lstrip("+"),
            "type": "text",
            "text": {"body": job["body"], "preview_url": False},
        }
        return _send(payload), job["body"]
    if sender:
        return sender(job["phone"], job["first"], job["proposal_id"] is not None)
    return send_template(job["phone"], job["first"], job["proposal_id"] is not None, job["template"])


def _continue_sequence(conn, job, cfg, now):
    if job["job_kind"] != "reminder" or job["cancel_requested"] or not cfg["automation_enabled"]:
        return
    if job["sequence_no"] >= cfg["max_reminders"] or job["sequence_no"] > len(cfg["sequence_days"]):
        return
    if associated_response(conn, job):
        return
    lead = conn.execute("SELECT * FROM leads WHERE id=?", (job["lead_id"],)).fetchone()
    if blocked_reason(conn, lead, job["proposal_id"]):
        return
    next_time = now + timedelta(days=cfg["sequence_days"][job["sequence_no"] - 1])
    child = conn.execute(
        """INSERT INTO followups(lead_id,proposal_id,due_at,channel,context_at,sequence_no,approval_status,
                 requested_by) VALUES(?,?,?,?,?,?,?,?)""",
        (
            job["lead_id"],
            job["proposal_id"],
            utcstamp(next_open(next_time, cfg)),
            job["channel"],
            job["context_at"],
            job["sequence_no"] + 1,
            "pending" if cfg["approval_required"] else "not_required",
            job["requested_by"],
        ),
    )
    attach_review_holds(conn, child.lastrowid)


def _finish(conn, job_id, result, error):
    now = datetime.now(timezone.utc)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        job = conn.execute(
            "SELECT * FROM followups WHERE id=? AND status='processing'", (job_id,)
        ).fetchone()
        if not job:
            return
        if error:
            if error.retryable and job["attempts"] < 3 and not job["cancel_requested"]:
                after = now + timedelta(minutes=2 ** job["attempts"])
                conn.execute(
                    """UPDATE followups SET status='pending',delivery_status='queued',retry_at=?,dispatch_at=NULL,
                             claimed_at=NULL,error=? WHERE id=?""",
                    (utcstamp(after), str(error), job_id),
                )
            else:
                delivery = "unknown" if error.uncertain else "failed"
                conn.execute(
                    "UPDATE followups SET status='failed',delivery_status=?,error=? WHERE id=?",
                    (delivery, str(error), job_id),
                )
                notify(conn, job["lead_id"], "Follow-up delivery needs review", str(error))
                _activity(conn, job["lead_id"], "followup", str(error))
            _log("worker.error", job_id, "unknown" if error.uncertain else "rejected")
            return
        provider_id, body = result
        delivery = "accepted" if job["channel"] == "whatsapp" else "local"
        conn.execute(
            """UPDATE followups SET status='completed',delivery_status=?,completed_at=?,provider_id=?,body=?,
                     error=CASE WHEN cancel_requested=1 THEN 'Cancellation arrived after dispatch began' ELSE '' END
                     WHERE id=?""",
            (delivery, utcstamp(now), provider_id, body, job_id),
        )
        conn.execute(
            """INSERT INTO messages(lead_id,followup_id,proposal_id,direction,channel,body,provider_id,created_at)
                     VALUES(?,?,?,'outbound',?,?,?,?)""",
            (job["lead_id"], job_id, job["proposal_id"], job["channel"], body, provider_id, utcstamp(now)),
        )
        conn.execute(
            "UPDATE leads SET last_outbound_at=max(coalesce(last_outbound_at,''),?) WHERE id=?",
            (utcstamp(now), job["lead_id"]),
        )
        _activity(
            conn,
            job["lead_id"],
            "followup",
            "Message saved to the local outbox."
            if delivery == "local"
            else "WhatsApp accepted the message.",
        )
        receipt = conn.execute(
            "SELECT status FROM whatsapp_receipts WHERE provider_id=?", (provider_id,)
        ).fetchone()
        if receipt:
            _delivery_update(conn, {"id": provider_id, "status": receipt["status"]})
            conn.execute("DELETE FROM whatsapp_receipts WHERE provider_id=?", (provider_id,))
        if not receipt or receipt["status"] != "failed":
            _continue_sequence(conn, job, settings(conn), now)
        _log("worker.complete", job_id, delivery)


def run_once(limit=100, sender=None):
    count = 0
    with closing(connect()) as conn:
        while count < limit:
            job = _prepare(conn)
            if job is None:
                break
            if job:
                try:
                    result = _outbound(job, sender)
                except DeliveryError as error:
                    _finish(conn, job["id"], None, error)
                else:
                    _finish(conn, job["id"], result, None)
            count += 1
    return count


def main():
    parser = argparse.ArgumentParser(description="Process scheduled SkyWave CRM follow-ups.")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", default=15, type=int)
    args = parser.parse_args()
    if args.interval < 1:
        parser.error("--interval must be positive")
    from manage import production_app

    logging.basicConfig(level=logging.INFO)
    with production_app().app_context():
        while True:
            try:
                processed = run_once()
                if args.once:
                    return
                if processed == 100:
                    continue
            except Exception:
                log.exception("Follow-up processing interrupted")
                if args.once:
                    raise
            time.sleep(args.interval)


if __name__ == "__main__":
    main()
