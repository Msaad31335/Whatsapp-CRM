"""Persisted business policy and record-level visibility shared by every CRM module."""

import copy
import json
import os
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Blueprint, abort, current_app, has_app_context, request
from core import audit, current_user, db, require_roles

bp = Blueprint("policy", __name__)
BASE = {
    "automation_enabled": True,
    "general_days": 2,
    "proposal_days": 3,
    "max_reminders": 1,
    "sequence_days": [2, 4],
    "working_days": list(range(7)),
    "opens": "00:00",
    "closes": "24:00",
    "timezone": "Asia/Karachi",
    "template_general": "",
    "template_proposal": "",
    "ai_enabled": True,
    "approval_required": False,
    "sales_shared_read": False,
}
POLICY_KEY = "business_policy_v1"


def messaging_mode(demo=None):
    """Use the same delivery mode in the operator UI, queue and live provider."""
    if (has_app_context() and current_app.config.get("DEMO")) or demo:
        return "outbox"
    return os.getenv("WHATSAPP_MODE", "outbox").lower()


def defaults():
    from ranking import DEFAULTS

    return copy.deepcopy({**BASE, **DEFAULTS})


def settings(conn=None):
    conn = conn if conn is not None else db()
    result = defaults()
    row = conn.execute("SELECT value FROM app_settings WHERE key=?", (POLICY_KEY,)).fetchone()
    if row:
        result.update(json.loads(row[0]))
    for key in ("template_general", "template_proposal"):
        fallback = os.getenv("WHATSAPP_" + key.upper(), "")
        if not result[key] and re.fullmatch(r"[a-z0-9_]{1,128}", fallback):
            result[key] = fallback
    return result


def can_manage(user=None):
    actor = current_user() if user is None else user
    return bool(actor and actor["role"] in ("admin", "manager"))


def scope_clause(alias="l", user=None, conn=None):
    """For authenticated reads against a leads alias. Mutation checks still require ownership."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", alias):
        raise ValueError("Invalid internal SQL alias")
    actor = current_user() if user is None else user
    if not actor:
        return "0", ()
    if can_manage(actor) or settings(conn)["sales_shared_read"]:
        return "1", ()
    return f"{alias}.owner_id=?", (actor["id"],)


def whole(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def validate(data):
    from ranking import validate_settings

    for key in ("automation_enabled", "ai_enabled", "approval_required", "sales_shared_read"):
        if type(data[key]) is not bool:
            raise ValueError(f"{key} must be true or false.")
    for key in ("general_days", "proposal_days"):
        if not whole(data[key], 1, 365):
            raise ValueError("Default intervals must be between 1 and 365 days.")
    if not whole(data["max_reminders"], 1, 10):
        raise ValueError("Choose a maximum of 1 to 10 reminders per context.")
    gaps = data["sequence_days"]
    if not isinstance(gaps, list) or len(gaps) > 9 or any(not whole(i, 1, 365) for i in gaps):
        raise ValueError("Enter up to nine additional reminder intervals of 1 to 365 days.")
    if len(gaps) < data["max_reminders"] - 1:
        raise ValueError("Enter an interval for each additional reminder.")
    days = data["working_days"]
    if (
        not isinstance(days, list)
        or not days
        or len(days) > 7
        or any(not whole(d, 0, 6) for d in days)
        or len(set(days)) != len(days)
    ):
        raise ValueError("Choose distinct working days from Monday through Sunday.")
    clock = r"(?:[01]\d|2[0-3]):[0-5]\d"
    if not isinstance(data["opens"], str) or not re.fullmatch(clock, data["opens"]):
        raise ValueError("Opening time must be HH:MM.")
    if not isinstance(data["closes"], str) or not re.fullmatch(clock + r"|24:00", data["closes"]):
        raise ValueError("Closing time must be HH:MM or 24:00.")
    if data["opens"] >= data["closes"]:
        raise ValueError("Closing time must be later than opening time on the same day.")
    try:
        if not isinstance(data["timezone"], str) or len(data["timezone"]) > 100:
            raise ValueError()
        ZoneInfo(data["timezone"])
    except (ValueError, ZoneInfoNotFoundError, TypeError):
        raise ValueError("Use a valid IANA business timezone, such as Asia/Karachi.") from None
    for key in ("template_general", "template_proposal"):
        name = data[key]
        if not isinstance(name, str) or (name and not re.fullmatch(r"[a-z0-9_]{1,128}", name)):
            raise ValueError("Template names may contain lowercase letters, digits and underscores.")
    validate_settings(data)


def public_configuration():
    from automation_rules import integration_status, queue_health

    cfg = settings()
    status = dict(integration_status(db()))
    checks = {
        key: bool(os.getenv(key, "").strip())
        for key in ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN")
    }
    checks["WHATSAPP_PHONE_NUMBER_ID"] = bool(
        re.fullmatch(r"[0-9]+", os.getenv("WHATSAPP_PHONE_NUMBER_ID", ""))
    )
    checks["WHATSAPP_GRAPH_VERSION"] = bool(
        re.fullmatch(r"v[1-9][0-9]*\.[0-9]+", os.getenv("WHATSAPP_GRAPH_VERSION", ""))
    )
    for key in ("template_general", "template_proposal"):
        checks["WHATSAPP_" + key.upper()] = bool(cfg[key])
    checks["WHATSAPP_TEMPLATE_LANGUAGE"] = bool(status["language"])
    status.update(checks=checks, configured=all(checks.values()))
    return {
        "settings": cfg,
        "integration": status,
        "worker": queue_health(db()),
        "role": current_user()["role"],
    }


@bp.get("/api/settings")
@require_roles("admin", "manager")
def read_settings():
    return public_configuration()


@bp.patch("/api/settings")
@require_roles("admin", "manager")
def update_settings():
    from ranking import DEFAULTS, recalculate

    body = request.get_json()
    if not isinstance(body, dict) or not isinstance(body.get("settings"), dict):
        abort(400, "Supply the settings you want to change.")
    fields = body["settings"]
    old = settings()
    if not fields or set(fields) - set(old):
        abort(400, "One or more setting names are missing or unrecognized.")
    changed = sorted(k for k in fields if fields[k] != old[k] or type(fields[k]) is not type(old[k]))
    if current_user()["role"] != "admin" and (set(changed) & (set(DEFAULTS) | {"sales_shared_read"})):
        abort(403, "An administrator must change access, ranking or classification policy.")
    reason = body.get("reason")
    if not isinstance(reason, str) or not 3 <= len(reason.strip()) <= 500:
        abort(400, "Record the reason for this settings change (3–500 characters).")
    new = {**old, **fields}
    try:
        validate(new)
    except (ValueError, TypeError) as error:
        abort(400, str(error))
    if changed:
        db().execute(
            "INSERT INTO app_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (POLICY_KEY, json.dumps(new, ensure_ascii=False)),
        )
        if set(changed) & {"classification_rules", "priority_thresholds", "scoring_weights"}:
            recalculate(db(), new)
        audit("settings.updated", f"Changed {', '.join(changed)}. Reason: {reason.strip()}")
    return public_configuration()


@bp.get("/api/preferences")
def preferences():
    cfg = settings()
    keys = (
        "timezone",
        "general_days",
        "proposal_days",
        "ai_enabled",
        "approval_required",
        "ranking_mode",
        "stage_transition_mode",
    )
    return {
        **{key: cfg[key] for key in keys},
        "mode": messaging_mode(),
    }
