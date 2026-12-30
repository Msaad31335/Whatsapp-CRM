"""Lead intake, prioritization, sales pipeline and proposal records for SkyWave."""

import io
import math
import re
from datetime import datetime, timezone
from hashlib import sha256
import json

from flask import Blueprint, jsonify, request, send_file

from core import audit, current_user, db, now
from policy import scope_clause, settings
from ranking import CATEGORIES, assess, rank_order
from domain_schema import migrate_crm as migrate_crm
from intake import register_intake
from automation import cancel_followups


bp = Blueprint("crm", __name__)
STAGES = ("New Lead", "Contacted", "Proposal Sent", "Follow-up", "Negotiation", "Won", "Lost")
PRIORITIES = ("High", "Medium", "Low")
PROPOSAL_STATES = ("Awaiting response", "Responded", "Accepted", "Rejected", "Superseded")
MAX_ROWS = 5000
UTC_NOW = "strftime('%Y-%m-%dT%H:%M:%SZ','now')"
LEAD_SELECT = """SELECT l.*, u.name AS owner_name,
    max(0,CAST(julianday(coalesce(l.closed_at,'now'))-julianday(l.created_at) AS INTEGER)) AS age_days,
    (SELECT min(due_at) FROM followups f WHERE f.lead_id=l.id AND f.status='pending') AS next_activity_at
    FROM leads l LEFT JOIN users u ON u.id=l.owner_id"""
PROPOSAL_SELECT = """SELECT p.*, l.name AS lead_name, u.name AS sender_name,
    EXISTS(SELECT 1 FROM proposal_files pdf WHERE pdf.proposal_id=p.id) AS has_pdf
    FROM proposals p JOIN leads l ON l.id=p.lead_id LEFT JOIN users u ON u.id=p.sent_by"""


class CrmError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class DuplicateLead(CrmError):
    def __init__(self):
        super().__init__("A lead with this email or phone already exists.", 409)


@bp.errorhandler(CrmError)
def invalid(exc):
    return jsonify(error=str(exc)), exc.status


def init_schema(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL, company TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL CHECK(category IN ('Industrial','Commercial','Residential','Small business')),
            category_source TEXT NOT NULL DEFAULT 'automatic',
            status TEXT NOT NULL DEFAULT 'New Lead' CHECK(status IN
                ('New Lead','Contacted','Proposal Sent','Follow-up','Negotiation','Won','Lost')),
            capacity_kw REAL NOT NULL DEFAULT 0, monthly_kwh REAL NOT NULL DEFAULT 0,
            estimated_value REAL NOT NULL DEFAULT 0, requirements TEXT NOT NULL DEFAULT '',
            score INTEGER NOT NULL CHECK(score BETWEEN 0 AND 100),
            priority TEXT NOT NULL CHECK(priority IN ('High','Medium','Low')),
            priority_override TEXT CHECK(priority_override IN ('High','Medium','Low')),
            score_reason TEXT NOT NULL DEFAULT '',
            owner_id INTEGER NOT NULL REFERENCES users(id),
            wa_opt_in INTEGER NOT NULL DEFAULT 0 CHECK(wa_opt_in IN (0,1)),
            do_not_contact INTEGER NOT NULL DEFAULT 0 CHECK(do_not_contact IN (0,1)),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
        );
        CREATE UNIQUE INDEX IF NOT EXISTS lead_email_unique ON leads(email COLLATE NOCASE) WHERE email<>'';
        CREATE UNIQUE INDEX IF NOT EXISTS lead_phone_unique ON leads(phone) WHERE phone<>'';
        CREATE INDEX IF NOT EXISTS lead_owner_stage ON leads(owner_id,status);
        CREATE INDEX IF NOT EXISTS lead_created ON leads(created_at);
        CREATE TABLE IF NOT EXISTS proposals (
            id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id),
            title TEXT NOT NULL, capacity_kw REAL NOT NULL DEFAULT 0, equipment TEXT NOT NULL DEFAULT '',
            amount REAL NOT NULL, notes TEXT NOT NULL DEFAULT '', sent_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Awaiting response' CHECK(status IN
                ('Awaiting response','Responded','Accepted','Rejected')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
        );
        CREATE INDEX IF NOT EXISTS proposal_lead_sent ON proposals(lead_id,sent_at);
        CREATE TABLE IF NOT EXISTS activities (
            id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id),
            user_id INTEGER REFERENCES users(id), kind TEXT NOT NULL, detail TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
        );
        CREATE INDEX IF NOT EXISTS activity_lead_time ON activities(lead_id,created_at,id);
    """)


def clean_text(value, label, maximum, required=False):
    if value is None:
        value = ""
    if not isinstance(value, (str, float, int)) or isinstance(value, bool):
        raise CrmError(f"{label} must be text.")
    result = str(value).strip()
    if len(result) > maximum or (required and not result):
        raise CrmError(
            f"{label} is required (up to {maximum} characters)."
            if required
            else f"{label} cannot exceed {maximum} characters."
        )
    return result


def numeric(value, label):
    if value is None or value == "":
        return 0.0
    try:
        if isinstance(value, bool):
            raise ValueError()
        raw = str(value).strip()
        if "," in raw and not re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?", raw):
            raise ValueError()
        number = float(raw.replace(",", ""))
    except (TypeError, ValueError, OverflowError):
        raise CrmError(f"{label} must be a nonnegative number.") from None
    if not math.isfinite(number) or not 0 <= number <= 1e15:
        raise CrmError(f"{label} is outside the supported range.")
    return number


def choice(value, options, label):
    key = str(value).strip().casefold()
    for item in options:
        if item.casefold() == key:
            return item
    raise CrmError(f"{label} must be one of {', '.join(options)}.")


def flag(value, label):
    if value in (None, ""):
        return 0
    key = str(value).strip().casefold()
    if key in ("1", "yes", "true", "y"):
        return 1
    if key in ("0", "no", "false", "n"):
        return 0
    raise CrmError(f"{label} must be yes or no.")


def contact_phone(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    raw = clean_text(value, "Phone", 55)
    if not raw:
        return ""
    if not re.fullmatch(r"\+?[\d\s().-]+", raw, re.ASCII):
        raise CrmError("Enter a valid phone number with country code.")
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0") and not raw.startswith("+"):
        digits = "92" + digits[1:]
    elif re.fullmatch(r"3\d{9}", digits) and not raw.startswith("+"):
        digits = "92" + digits
    if not re.fullmatch(r"[1-9]\d{7,14}", digits):
        raise CrmError("Enter a valid phone number with country code.")
    return "+" + digits


def as_date(value, label):
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        raise CrmError(f"{label} must be an ISO date and time with a timezone.") from None


def stamp(value):
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def json_body():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise CrmError("Send a JSON object.")
    return body


def record_activity(lead_id, actor, kind, detail):
    db().execute(
        "INSERT INTO activities(lead_id,user_id,kind,detail) VALUES(?,?,?,?)",
        (lead_id, actor, kind, detail),
    )


LEAD_INPUTS = {
    "name",
    "company",
    "email",
    "phone",
    "category",
    "status",
    "capacity_kw",
    "monthly_kwh",
    "estimated_value",
    "requirements",
    "priority_override",
    "owner_id",
    "wa_opt_in",
    "do_not_contact",
    "business_type",
    "rank_tier_override",
    "override_reason",
    "won_value",
    "lost_reason",
    "reopen_reason",
    "consent_source",
}


def ident(value, label):
    try:
        if isinstance(value, bool) or not re.fullmatch(r"[1-9][0-9]{0,17}", str(value)):
            raise ValueError()
        return int(value)
    except (ValueError, TypeError, OverflowError):
        raise CrmError(f"Select a valid {label}.") from None


def normalized(data, default_owner, existing=None, policy=None):
    merged = dict(existing or {})
    merged.update(data)
    out = {}
    for key, maximum in (
        ("name", 160),
        ("company", 180),
        ("requirements", 5000),
        ("email", 254),
        ("business_type", 160),
    ):
        out[key] = clean_text(merged.get(key), key.title(), maximum, key == "name")
    out["email"] = out["email"].casefold()
    if out["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", out["email"]):
        raise CrmError("Enter a valid email address.")
    out["phone"] = contact_phone(merged.get("phone"))
    if not (out["phone"] or out["email"]):
        raise CrmError("Provide a phone number or email address.")
    for key in ("capacity_kw", "monthly_kwh", "estimated_value"):
        out[key] = numeric(merged.get(key), key.replace("_", " ").title())
    manual_category = (
        data.get("category")
        if "category" in data
        else (merged.get("category") if merged.get("category_source") == "manual" else None)
    )
    out["category"] = choice(manual_category, CATEGORIES, "Category") if manual_category else None
    out["category_source"] = "manual" if manual_category else "automatic"
    out["status"] = choice(merged.get("status") or "New Lead", STAGES, "Status")
    override = merged.get("priority_override")
    out["priority_override"] = choice(override, PRIORITIES, "Priority") if override else None
    out["owner_id"] = ident(merged.get("owner_id", default_owner), "sales representative")
    if not existing or existing["owner_id"] != out["owner_id"]:
        if not db().execute("SELECT 1 FROM users WHERE id=? AND active=1", (out["owner_id"],)).fetchone():
            raise CrmError("Select an active sales representative.")
    out["do_not_contact"] = flag(merged.get("do_not_contact"), "Do not contact")
    out["wa_opt_in"] = flag(merged.get("wa_opt_in"), "WhatsApp consent")
    if out["do_not_contact"]:
        out["wa_opt_in"] = 0
    source = clean_text(data.get("consent_source"), "Consent source", 250)
    if existing and existing["do_not_contact"] and not out["do_not_contact"] and not source:
        raise CrmError(
            "Record the customer's new permission in the consent source before lifting an opt-out.", 409
        )
    if existing and out["phone"] != existing["phone"]:
        # An unchanged checkbox cannot transfer permission to a different number.
        if "wa_opt_in" not in data or not source:
            out["wa_opt_in"] = 0
    if out["wa_opt_in"] and not out["phone"]:
        raise CrmError("WhatsApp consent requires a phone number.")
    tier = merged.get("rank_tier_override")
    out["rank_tier_override"] = None if tier in (None, "") else ident(tier, "tier")
    if out["rank_tier_override"] not in (None, 1, 2, 3):
        raise CrmError("A tier override must be 1, 2 or 3.")
    out["override_reason"] = clean_text(merged.get("override_reason"), "Override reason", 1000)
    assess(out, policy if policy is not None else settings())
    return out


def check_fields(data, allowed):
    extra = set(data) - allowed
    if extra:
        raise CrmError("Unrecognized field: " + sorted(extra)[0])


def get_lead(lead_id, mutate=False, internal=False):
    clause, params = ("1", ()) if internal else scope_clause("l")
    row = db().execute(LEAD_SELECT + f" WHERE l.id=? AND ({clause})", (lead_id, *params)).fetchone()
    if row is None:
        raise CrmError("Lead not found.", 404)
    if mutate:
        user = current_user()
        if user["role"] == "sales" and row["owner_id"] != user["id"]:
            raise CrmError("Only the assigned representative or a manager can edit this lead.", 403)
    return dict(row)


def check_authority(data, actor, old=None):
    old = old or {}
    priority_change = any(
        k in data and (data[k] or None) != old.get(k) for k in ("priority_override", "rank_tier_override")
    )
    category_change = (
        bool(old)
        and "category" in data
        and ((data["category"] or "") != (old["category"] if old["category_source"] == "manual" else ""))
    )
    if actor["role"] == "sales" and (
        priority_change or ("owner_id" in data and ident(data["owner_id"], "owner") != actor["id"])
    ):
        raise CrmError("Manager access is required to change the owner or ranking.", 403)
    if priority_change or category_change:
        clean_text(data.get("override_reason"), "Override reason", 1000, True)


def check_unique(values, excluding=0):
    if (
        db()
        .execute(
            """SELECT 1 FROM leads WHERE id<>? AND
        ((?<>'' AND email=? COLLATE NOCASE) OR (?<>'' AND phone=?))""",
            (excluding, values["email"], values["email"], values["phone"], values["phone"]),
        )
        .fetchone()
    ):
        raise DuplicateLead()


def closure_fields(data, stage):
    if stage == "Won":
        value = numeric(data.get("won_value"), "Confirmed project value")
        if value <= 0:
            raise CrmError("Enter the actual confirmed PKR value to mark this deal won.")
        return {"closed_at": now(), "won_value": value, "lost_reason": ""}
    if stage == "Lost":
        return {
            "closed_at": now(),
            "won_value": None,
            "lost_reason": clean_text(data.get("lost_reason"), "Lost reason", 1000, True),
        }
    return {"closed_at": None, "won_value": None, "lost_reason": ""}


def record_stage(lead_id, before, after, actor_id, reason="", closed=None, occurred=None):
    closed = closed or {}
    db().execute(
        """INSERT INTO stage_history(lead_id,from_stage,to_stage,user_id,reason,occurred_at,won_value,lost_reason)
                    VALUES(?,?,?,?,?,?,?,?)""",
        (
            lead_id,
            before,
            after,
            actor_id,
            reason,
            occurred or now(),
            closed.get("won_value"),
            closed.get("lost_reason", ""),
        ),
    )


def insert_lead(values, actor_id, data):
    from automation import record_consent

    close = closure_fields(data, values["status"])
    values = {**values, **close}
    cur = db().execute(
        f"INSERT INTO leads({','.join(values)}) VALUES({','.join('?' for _ in values)})",
        tuple(values.values()),
    )
    lid = cur.lastrowid
    record_stage(lid, None, values["status"], actor_id, "Lead created", close)
    record_activity(lid, actor_id, "Lead created", "Lead added to the sales pipeline.")
    if values["wa_opt_in"] or values["do_not_contact"]:
        source = clean_text(
            data.get("consent_source") or "Staff-recorded contact preference", "Consent source", 250
        )
        record_consent(db(), lid, bool(values["wa_opt_in"]), source, actor_id)
    return lid


def create_lead(data, owner_id=None):
    check_fields(data, LEAD_INPUTS)
    if owner_id is None:
        owner_id = current_user()["id"]
    values = normalized(data, owner_id)
    check_unique(values)
    lid = insert_lead(values, owner_id, data)
    return get_lead(lid, internal=True)


@bp.get("/api/leads")
def list_leads():
    scope, params = scope_clause("l")
    clauses, args = [scope], list(params)
    if request.args.get("review") == "1":
        clauses.append("l.classification_confidence='Low'")
    for key in ("category", "priority", "status", "owner_id"):
        value = request.args.get(key)
        if value:
            clauses.append(f"l.{key}=?")
            args.append(value)
    term = request.args.get("q", "").strip()
    if term:
        clauses.append("(instr(lower(l.name||' '||l.company||' '||l.email||' '||l.phone),lower(?))>0)")
        args.append(term)
    for param, op in (("date_from", ">="), ("date_to", "<=")):
        value = request.args.get(param)
        if value:
            clauses.append(f"substr(l.created_at,1,10){op}?")
            args.append(value)
    query = LEAD_SELECT + (" WHERE " + " AND ".join(clauses) if clauses else "")
    query += " ORDER BY " + rank_order("l", settings())
    if request.args.get("limit"):
        query += " LIMIT ? OFFSET ?"
        limit = min(ident(request.args["limit"], "limit"), MAX_ROWS)
        offset = request.args.get("offset", "0")
        args.extend([limit, 0 if offset == "0" else ident(offset, "offset")])
    return jsonify(leads=[dict(r) for r in db().execute(query, args)])


@bp.post("/api/leads")
def add_lead():
    data = json_body()
    actor = current_user()
    check_authority(data, actor)
    lead = create_lead(data, actor["id"])
    audit("lead.created", lead["name"], lead["id"])
    if lead["priority_override"] or lead["rank_tier_override"]:
        audit("lead.ranking_override", lead["override_reason"], lead["id"])
    return jsonify(lead=lead), 201


@bp.get("/api/leads/<int:lead_id>")
def detail(lead_id):
    lead = get_lead(lead_id)
    proposals = db().execute(
        PROPOSAL_SELECT + " WHERE l.id=? ORDER BY p.sent_at DESC,p.id DESC", (lead_id,)
    )
    events = db().execute(
        """SELECT a.*,u.name AS user_name FROM activities a LEFT JOIN users u ON u.id=a.user_id
                            WHERE a.lead_id=? ORDER BY a.created_at DESC,a.id DESC""",
        (lead_id,),
    )
    stages = db().execute(
        "SELECT * FROM stage_history WHERE lead_id=? ORDER BY occurred_at DESC,id DESC", (lead_id,)
    )
    responses = db().execute(
        """SELECT h.*,p.number FROM proposal_history h JOIN proposals p ON p.id=h.proposal_id
                                WHERE p.lead_id=? ORDER BY h.occurred_at DESC,h.id DESC""",
        (lead_id,),
    )
    return jsonify(
        lead=lead,
        proposals=[dict(p) for p in proposals],
        activities=[dict(e) for e in events],
        stage_history=[dict(x) for x in stages],
        proposal_history=[dict(x) for x in responses],
    )


def validate_transition(before, after, policy):
    if before == after or after == "Lost" or before in ("Won", "Lost"):
        return
    if policy["stage_transition_mode"] == "sequential" and STAGES.index(after) != STAGES.index(before) + 1:
        raise CrmError("The workspace requires advancing one sales stage at a time.", 409)


@bp.patch("/api/leads/<int:lead_id>")
def edit_lead(lead_id):
    from automation import record_consent

    old = get_lead(lead_id, mutate=True)
    data = json_body()
    check_fields(data, LEAD_INPUTS)
    actor = current_user()
    check_authority(data, actor, old)
    policy = settings()
    values = normalized(data, old["owner_id"], old, policy)
    check_unique(values, lead_id)
    stage = values["status"]
    reopened = old["status"] in ("Won", "Lost") and old["status"] != stage
    if reopened:
        if stage in ("Won", "Lost"):
            raise CrmError("Reopen the deal before changing its outcome.", 409)
        if actor["role"] == "sales":
            raise CrmError("A manager or administrator must reopen closed deals.", 403)
        clean_text(data.get("reopen_reason"), "Reopen reason", 1000, True)
    if old["status"] != stage:
        validate_transition(old["status"], stage, policy)
        close = closure_fields(data, stage)
        values.update(close)
        record_stage(
            lead_id,
            old["status"],
            stage,
            actor["id"],
            data.get("reopen_reason") or close["lost_reason"],
            close,
        )
    changed = [k for k, v in values.items() if old[k] != v]
    if changed:
        assignments = ",".join(f"{key}=?" for key in changed)
        db().execute(
            f"UPDATE leads SET {assignments},updated_at=({UTC_NOW}) WHERE id=?",
            [values[k] for k in changed] + [lead_id],
        )
        if "phone" in changed:
            db().execute("DELETE FROM whatsapp_identities WHERE lead_id=?", (lead_id,))
            db().execute(
                "UPDATE messages SET window_verified=0 WHERE lead_id=? AND window_verified=1", (lead_id,)
            )
        if any(k in changed for k in ("wa_opt_in", "do_not_contact")) or (
            "phone" in changed and values["wa_opt_in"]
        ):
            source = clean_text(
                data.get("consent_source") or "Staff-recorded contact preference", "Consent source", 250
            )
            record_consent(db(), lead_id, bool(values["wa_opt_in"]), source, actor["id"])
        if (
            values["do_not_contact"]
            or stage in ("Won", "Lost")
            or (old["wa_opt_in"] and not values["wa_opt_in"])
            or "phone" in changed
        ):
            cancel_followups(lead_id, "Contact permissions, number or deal status changed.")
        detail_text = "Updated " + ", ".join(k.replace("_", " ") for k in changed) + "."
        if "status" in changed:
            detail_text = f"Stage changed from {old['status']} to {stage}. " + detail_text
        record_activity(lead_id, actor["id"], "Lead updated", detail_text)
        audit("lead.updated", detail_text, lead_id)
        if any(k in changed for k in ("category", "category_source", "classification_confidence")):
            audit(
                "lead.reclassified",
                f"{old['category']} → {values['category']}. "
                + (
                    values["override_reason"]
                    if data.get("override_reason")
                    else values["classification_reason"]
                ),
                lead_id,
            )
        if any(k in changed for k in ("priority_override", "rank_tier_override")):
            audit("lead.ranking_override", values["override_reason"], lead_id)
        if reopened:
            audit("lead.reopened", data["reopen_reason"], lead_id)
    return jsonify(lead=get_lead(lead_id))


def actual_time(raw, label):
    value = as_date(raw, label)
    if value > datetime.now(timezone.utc):
        raise CrmError(f"{label} cannot be in the future.")
    return stamp(value)


def schedule_event(lead_id, occurred_at, proposal_id, data):
    from automation import schedule_from_event

    result = schedule_from_event(
        lead_id,
        occurred_at,
        proposal_id,
        interval=data.get("followup_days"),
        custom_at=data.get("followup_at"),
    )
    return {
        **result,
        "status": "scheduled" if result.get("id") else "skipped",
        "message": result.get("restriction")
        or ("Follow-up scheduled." if result.get("id") else "No automated follow-up."),
    }


@bp.post("/api/leads/<int:lead_id>/contact")
def initial_contact(lead_id):
    lead = get_lead(lead_id, mutate=True)
    data = json_body()
    timestamp = actual_time(data.get("contact_at"), "Actual initial contact time")
    if lead["initial_contact_at"]:
        if timestamp != lead["initial_contact_at"]:
            raise CrmError("Initial contact is already recorded.", 409)
        return jsonify(
            lead=lead,
            scheduling={"status": "unchanged", "message": "Initial contact already recorded.", "id": None},
        )
    if lead["status"] in ("Won", "Lost"):
        raise CrmError("Reopen the opportunity before recording new contact.", 409)
    actor = current_user()["id"]
    stage = "Contacted" if lead["status"] == "New Lead" else lead["status"]
    db().execute(
        f"""UPDATE leads SET initial_contact_at=?,last_outbound_at=max(coalesce(last_outbound_at,''),?),
                     status=?,updated_at=({UTC_NOW}) WHERE id=?""",
        (timestamp, timestamp, stage, lead_id),
    )
    if stage != lead["status"]:
        record_stage(lead_id, lead["status"], stage, actor, "Initial customer contact", occurred=timestamp)
    record_activity(lead_id, actor, "Initial contact", "Actual contact recorded at " + timestamp)
    outcome = schedule_event(lead_id, timestamp, None, data)
    audit("lead.initial_contact", timestamp + ". " + outcome["message"], lead_id)
    return jsonify(lead=get_lead(lead_id), scheduling=outcome), 201


@bp.post("/api/leads/<int:lead_id>/activities")
def add_note(lead_id):
    get_lead(lead_id, mutate=True)
    data = json_body()
    text = clean_text(data.get("detail"), "Activity note", 5000, True)
    record_activity(lead_id, current_user()["id"], "Note", text)
    db().execute(f"UPDATE leads SET updated_at=({UTC_NOW}) WHERE id=?", (lead_id,))
    audit("lead.note_added", "Sales activity recorded", lead_id)
    return jsonify(ok=True), 201


@bp.get("/api/proposals")
def list_proposals():
    scope, args = scope_clause("l")
    rows = db().execute(PROPOSAL_SELECT + f" WHERE ({scope}) ORDER BY p.sent_at DESC,p.id DESC", args)
    return jsonify(proposals=[dict(row) for row in rows])


def record_proposal_status(conn, proposal_id, status, note, actor_id=None, at=None):
    row = conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
    if row is None:
        raise CrmError("Proposal not found.", 404)
    if row["status"] == status:
        return
    if row["status"] == "Superseded":
        raise CrmError("A superseded version is read-only.", 409)
    at = at or now()
    conn.execute("UPDATE proposals SET status=?,updated_at=? WHERE id=?", (status, at, proposal_id))
    conn.execute(
        """INSERT INTO proposal_history(proposal_id,from_status,to_status,reason,user_id,occurred_at)
                    VALUES(?,?,?,?,?,?)""",
        (proposal_id, row["status"], status, note, actor_id, at),
    )
    if status != "Awaiting response":
        cancel_followups(row["lead_id"], note, proposal_id=proposal_id)
    if status in ("Responded", "Accepted", "Rejected"):
        conn.execute(
            """UPDATE leads SET last_response_at=max(coalesce(last_response_at,''),?),updated_at=?
                        WHERE id=?""",
            (at, now(), row["lead_id"]),
        )


@bp.post("/api/proposals")
def add_proposal():
    pdf = None
    if request.mimetype == "multipart/form-data":
        try:
            data = json.loads(request.form.get("data", ""))
        except ValueError:
            raise CrmError("Send the proposal fields as JSON in the data form field.") from None
        if not isinstance(data, dict):
            raise CrmError("Send a proposal object in the data field.")
    else:
        data = json_body()
    lead = get_lead(ident(data.get("lead_id"), "lead"), mutate=True)
    if lead["status"] in ("Won", "Lost"):
        raise CrmError("Reopen the deal before recording a proposal.", 409)
    if "file" in request.files:
        from proposal_documents import read_pdf

        try:
            pdf = read_pdf(request.files["file"])
        except ValueError as exc:
            raise CrmError(str(exc)) from exc
    title = clean_text(data.get("title"), "Proposal title", 200, True)
    amount = numeric(data.get("amount"), "Proposal amount")
    if amount <= 0:
        raise CrmError("Proposal amount must be greater than zero.")
    capacity = numeric(data.get("capacity_kw", lead["capacity_kw"]), "Capacity")
    equipment = clean_text(data.get("equipment"), "Equipment", 2500)
    notes = clean_text(data.get("notes"), "Notes", 5000)
    requirements = clean_text(data.get("installation_requirements"), "Installation requirements", 5000)
    channel = clean_text(data.get("sending_channel") or "Unrecorded", "Sending channel", 80, True)
    sent = actual_time(data["sent_at"], "Sending date") if data.get("sent_at") else now()
    previous = None
    version = 1
    if data.get("revision_of") not in (None, ""):
        previous = ident(data["revision_of"], "proposal version")
        old = (
            db()
            .execute("SELECT * FROM proposals WHERE id=? AND lead_id=?", (previous, lead["id"]))
            .fetchone()
        )
        if not old:
            raise CrmError("The previous proposal must belong to this opportunity.", 404)
        if old["status"] == "Superseded" or sent < old["sent_at"]:
            raise CrmError(
                "Revise the latest version and use a sending time on or after its dispatch.", 409
            )
        version = old["version"] + 1
    stage = "Proposal Sent" if lead["status"] in ("New Lead", "Contacted") else lead["status"]
    validate_transition(lead["status"], stage, settings())
    actor = current_user()["id"]
    cur = db().execute(
        """INSERT INTO proposals(lead_id,title,capacity_kw,equipment,amount,notes,sent_at,
        installation_requirements,sending_channel,sent_by,revision_of,version) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            lead["id"],
            title,
            capacity,
            equipment,
            amount,
            notes,
            sent,
            requirements,
            channel,
            actor,
            previous,
            version,
        ),
    )
    pid = cur.lastrowid
    if pdf:
        db().execute(
            """INSERT INTO proposal_files(proposal_id,filename,content,sha256,uploaded_by,uploaded_at)
                        VALUES(?,?,?,?,?,?)""",
            (pid, pdf[0], pdf[1], sha256(pdf[1]).hexdigest(), actor, now()),
        )
    if previous:
        record_proposal_status(
            db(), previous, "Superseded", f"Replaced by proposal #{pid}, version {version}.", actor
        )
    outcome = schedule_event(lead["id"], sent, pid, data)
    db().execute(
        f"""UPDATE leads SET status=?,last_outbound_at=max(coalesce(last_outbound_at,''),?),updated_at=({UTC_NOW})
                     WHERE id=?""",
        (stage, sent, lead["id"]),
    )
    if stage != lead["status"]:
        record_stage(lead["id"], lead["status"], stage, actor, "Proposal dispatched", occurred=sent)
    record_activity(lead["id"], actor, "Proposal sent", f"{title} · sent {sent}")
    audit("proposal.created", f"{title} (version {version}, {channel})", lead["id"])
    row = db().execute(PROPOSAL_SELECT + " WHERE p.id=?", (pid,)).fetchone()
    return jsonify(proposal=dict(row), scheduling=outcome), 201


@bp.get("/api/proposals/<int:proposal_id>/pdf")
def proposal_pdf(proposal_id):
    scope, params = scope_clause("l")
    row = (
        db()
        .execute(
            f"""SELECT f.* FROM proposal_files f JOIN proposals p ON p.id=f.proposal_id
        JOIN leads l ON l.id=p.lead_id WHERE f.proposal_id=? AND ({scope})""",
            (proposal_id, *params),
        )
        .fetchone()
    )
    if not row:
        raise CrmError("Proposal document not found.", 404)
    response = send_file(
        io.BytesIO(row["content"]),
        mimetype="application/pdf",
        download_name=row["filename"],
        as_attachment=request.args.get("download") == "1",
        max_age=0,
        conditional=False,
    )
    response.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; frame-ancestors 'self'"
    return response


@bp.patch("/api/proposals/<int:proposal_id>")
def update_proposal(proposal_id):
    scope, params = scope_clause("l")
    row = db().execute(PROPOSAL_SELECT + f" WHERE p.id=? AND ({scope})", (proposal_id, *params)).fetchone()
    if row is None:
        raise CrmError("Proposal not found.", 404)
    get_lead(row["lead_id"], mutate=True)
    data = json_body()
    status = choice(data.get("status"), PROPOSAL_STATES, "Proposal status")
    if status == "Superseded":
        raise CrmError("Record a revision to supersede a proposal.", 409)
    if row["status"] != status:
        description = clean_text(
            data.get("reason") or f"{row['title']} marked {status.lower()}.", "Response note", 1500
        )
        record_proposal_status(db(), proposal_id, status, description, current_user()["id"])
        record_activity(row["lead_id"], current_user()["id"], "Proposal updated", description)
        audit("proposal.updated", description, row["lead_id"])
    return jsonify(
        proposal=dict(db().execute(PROPOSAL_SELECT + " WHERE p.id=?", (proposal_id,)).fetchone())
    )


# Register spreadsheet endpoints on the same blueprint so domain errors share one handler.
register_intake(bp)
