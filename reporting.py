"""One permission-scoped cohort for management metrics, drilldowns and exports."""

import csv
import io
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, request, send_file
from openpyxl import Workbook

from core import audit, db, now
from crm import CATEGORIES, STAGES
from policy import scope_clause, settings
from ranking import rank_order

bp = Blueprint("reporting", __name__)
OPEN = "c.status NOT IN ('Won','Lost')"
AGE = "max(0,julianday(:at)-julianday(c.created_at))"
AGES = {"0–7 days": f"{AGE}<8", "8–30 days": f"{AGE}>=8 AND {AGE}<31", "31+ days": f"{AGE}>=31"}
FIRST_REPLY = """(SELECT min(m.created_at) FROM messages m WHERE m.lead_id=c.id
                  AND m.direction='inbound' AND m.created_at>=c.initial_contact_at)"""
HOURS = f"(julianday({FIRST_REPLY})-julianday(c.initial_contact_at))*24"
METRICS = {
    "total": "All opportunities in the selected cohort.",
    "high": "Opportunities with current effective priority High.",
    "open": "Opportunities in a stage other than Won or Lost.",
    "pipeline_value": "Sum of estimated PKR value for open opportunities.",
    "total_value": "Sum of estimated PKR value across the cohort.",
    "confirmed_value": "Sum of recorded confirmed PKR values for opportunities currently Won. Unknown historical values are excluded.",
    "won": "Opportunities currently Won.",
    "lost": "Opportunities currently Lost.",
    "conversion": "Won opportunities divided by all opportunities in the cohort, expressed as a percentage.",
    "proposals": "Sent proposal versions, including subsequently superseded versions.",
    "awaiting": "Sent proposal versions currently awaiting a response.",
    "pending": "Timed follow-ups in the pending state, including overdue work.",
    "upcoming": "Pending timed follow-ups due at or after the report timestamp.",
    "overdue": "Pending timed follow-ups due before the report timestamp.",
    "completed": "Timed follow-ups recorded as completed. Live provider acceptance precedes a delivery receipt.",
    "failed": "Timed follow-ups currently failed, including unresolved delivery outcomes.",
    "age": "Elapsed days since creation for currently open opportunities.",
    "response": "Average hours from recorded initial contact to the first logged inbound message at or after that contact; includes only observed pairs.",
    "monthly": "Count and confirmed PKR value of currently won deals grouped by actual close month. Legacy deals with an unknown close date are excluded.",
}


def month_start(d, delta):
    index = d.year * 12 + d.month - 1 + delta
    return date(index // 12, index % 12 + 1, 1)


def get_dates(args):
    result = {}
    for key in ("from", "to"):
        if value := args.get(key):
            try:
                result[key] = date.fromisoformat(value)
                if not 1900 <= result[key].year <= 9900:
                    raise ValueError()
            except ValueError:
                abort(400, "Enter valid reporting dates between 1900 and 9900.")
    if "from" in result and "to" in result and result["from"] > result["to"]:
        abort(400, "The end date must follow the start date.")
    return result


# Keep the visible metric columns stable and append the same evidence in every export.
LEAD_DETAILS = """c.category,c.priority,c.score,c.capacity_kw,c.classification_confidence,
                  (SELECT name FROM users WHERE id=c.owner_id) representative"""


class Report:
    def __init__(self, args):
        self.conn = db()
        if not self.conn.in_transaction:
            self.conn.execute("BEGIN")
        self.policy = settings(self.conn)
        self.zone = ZoneInfo(self.policy["timezone"])
        self.conn.create_function("business_day", 1, self.business_day, deterministic=True)
        self.args = args
        self.dates = get_dates(args)
        self.basis = args.get("basis", "lead")
        if self.basis not in ("lead", "proposal", "closure"):
            abort(400, "Choose lead creation, proposal dispatch or deal closure as the date basis.")
        self.params = {"at": now()}
        allowed, owner = scope_clause("l", conn=self.conn)
        if owner:
            allowed = allowed.replace("? ", ":viewer ").replace("?", ":viewer")
            self.params["viewer"] = owner[0]
        conditions = [allowed]
        for key in ("category", "priority", "status", "owner_id"):
            if value := args.get(key):
                conditions.append(f"l.{key}=:{key}")
                self.params[key] = value
        for key, day in self.dates.items():
            boundary = day + timedelta(days=1 if key == "to" else 0)
            local = datetime.combine(boundary, time.min, tzinfo=self.zone)
            self.params[key] = local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        proposal_window = self.window("p.sent_at")
        if self.basis == "proposal":
            conditions.append(
                f"EXISTS (SELECT 1 FROM proposals p WHERE p.lead_id=l.id AND {proposal_window})"
            )
        else:
            stamp = "l.closed_at" if self.basis == "closure" else "l.created_at"
            conditions.append(self.window(stamp))
            if self.basis == "closure":
                conditions.append("l.closed_at IS NOT NULL")
        self.prefix = (
            "WITH cohort AS (SELECT l.* FROM leads l WHERE "
            + " AND ".join(conditions)
            + """),
            sent AS (SELECT p.* FROM proposals p JOIN cohort c ON c.id=p.lead_id WHERE """
        )
        self.prefix += (
            (proposal_window if self.basis == "proposal" else "1")
            + """),
            jobs AS (SELECT f.* FROM followups f JOIN cohort c ON c.id=f.lead_id WHERE f.job_kind='reminder') """
        )
        self.order = rank_order("c", self.policy)
        self.end = self.dates.get("to", datetime.now(self.zone).date())

    def window(self, field):
        parts = []
        if "from" in self.dates:
            parts.append(f"{field}>=:from")
        if "to" in self.dates:
            parts.append(f"{field}<:to")
        return " AND ".join(parts) or "1"

    def business_day(self, stamp):
        if not stamp:
            return None
        return (
            datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            .astimezone(self.zone)
            .date()
            .isoformat()
        )

    def query(self, sql, **extra):
        return self.conn.execute(self.prefix + sql, {**self.params, **extra})

    def rows(self, sql, **extra):
        return [dict(r) for r in self.query(sql, **extra)]

    def counts(self, sql):
        return {r[0]: r[1] for r in self.query(sql)}

    def records(self, metric):
        if metric not in METRICS:
            abort(400, "Choose a supported report metric.")
        p = {"metric": metric}
        if metric in ("proposals", "awaiting"):
            where = "p.status='Awaiting response'" if metric == "awaiting" else "1"
            sql = f"""SELECT p.id,p.lead_id,c.name,c.company,p.status,p.sent_at event_at,p.amount value,{LEAD_DETAILS}
                FROM sent p JOIN cohort c ON c.id=p.lead_id WHERE {where} ORDER BY p.sent_at DESC,p.id DESC"""
        elif metric in ("pending", "upcoming", "overdue", "completed", "failed"):
            status = metric if metric in ("completed", "failed") else "pending"
            due = {"upcoming": " AND f.due_at>=:at", "overdue": " AND f.due_at<:at"}.get(metric, "")
            sql = f"""SELECT f.id,f.lead_id,c.name,c.company,f.status,f.due_at event_at,NULL value,{LEAD_DETAILS}
                FROM jobs f JOIN cohort c ON c.id=f.lead_id WHERE f.status=:job_status{due} ORDER BY f.due_at,f.id"""
            p["job_status"] = status
        else:
            where = {
                "high": "c.priority='High'",
                "won": "c.status='Won'",
                "lost": "c.status='Lost'",
                "confirmed_value": "c.status='Won' AND c.won_value IS NOT NULL",
                "open": OPEN,
                "pipeline_value": OPEN,
                "age": OPEN,
                "response": f"{FIRST_REPLY} IS NOT NULL",
                "monthly": "c.status='Won' AND c.closed_at IS NOT NULL",
            }.get(metric, "1")
            value = {
                "won": "c.won_value",
                "confirmed_value": "c.won_value",
                "monthly": "c.won_value",
                "response": HOURS,
                "age": AGE,
            }.get(metric, "c.estimated_value")
            stamp = {
                "confirmed_value": "c.closed_at",
                "monthly": "c.closed_at",
                "won": "c.closed_at",
                "lost": "c.closed_at",
                "response": FIRST_REPLY,
            }.get(metric, "c.created_at")
            if metric == "age" and self.args.get("age_bucket"):
                bucket = self.args["age_bucket"]
                if bucket not in AGES:
                    abort(400, "Unknown age band.")
                where += " AND " + AGES[bucket]
            if metric == "monthly" and self.args.get("month"):
                month = self.args["month"]
                if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
                    abort(400, "Use YYYY-MM for the close month.")
                where += " AND substr(business_day(c.closed_at),1,7)=:month"
                p["month"] = month
            sql = f"""SELECT c.id,c.id lead_id,c.name,c.company,c.status,{stamp} event_at,{value} value,{LEAD_DETAILS}
                FROM cohort c WHERE {where} ORDER BY {self.order}"""
        return sql, p


@bp.get("/api/dashboard")
def dashboard():
    r = Report(request.args)
    stages = r.counts("SELECT status,count(*) FROM cohort GROUP BY status")
    cats = r.counts("SELECT category,count(*) FROM cohort GROUP BY category")
    summary = r.rows(f"""SELECT count(*) total,coalesce(sum(priority='High'),0) high,
        coalesce(sum(CASE WHEN {OPEN} THEN estimated_value ELSE 0 END),0) pipeline_value,
        coalesce(sum(estimated_value),0) total_value,coalesce(sum(CASE WHEN status='Won' THEN won_value END),0) confirmed_value,
        coalesce(avg(CASE WHEN {OPEN} THEN {AGE} END),0) avg_age,avg({HOURS}) avg_response_hours,
        count({FIRST_REPLY}) response_count FROM cohort c""")[0]
    proposals = r.counts("SELECT status,count(*) FROM sent GROUP BY status")
    jobs = r.counts("SELECT status,count(*) FROM jobs GROUP BY status")
    overdue = r.query("SELECT count(*) FROM jobs WHERE status='pending' AND due_at<:at").fetchone()[0]
    won = stages.get("Won", 0)
    summary.update(
        proposals=sum(proposals.values()),
        awaiting=proposals.get("Awaiting response", 0),
        won=won,
        lost=stages.get("Lost", 0),
        conversion=round(100 * won / max(1, summary["total"]), 1),
        pending=jobs.get("pending", 0),
        overdue=overdue,
        upcoming=jobs.get("pending", 0) - overdue,
        completed=jobs.get("completed", 0),
        failed=jobs.get("failed", 0),
    )
    teams = r.rows(f"""SELECT u.id,u.name,u.role,count(*) leads,sum(c.status='Won') won,
        sum(CASE WHEN {OPEN} THEN estimated_value ELSE 0 END) value,
        coalesce(sum(CASE WHEN c.status='Won' THEN c.won_value END),0) confirmed_value
        FROM cohort c JOIN users u ON u.id=c.owner_id GROUP BY u.id ORDER BY won DESC,leads DESC,u.name""")
    top = r.rows(f"""SELECT c.id,c.name,c.company,c.category,c.priority,c.estimated_value,c.score,c.capacity_kw,c.status,
        u.name owner FROM cohort c LEFT JOIN users u ON u.id=c.owner_id WHERE {OPEN} ORDER BY {r.order} LIMIT 5""")
    agenda = r.rows("""SELECT f.id,f.lead_id,c.name,c.company,f.due_at,f.proposal_id FROM jobs f JOIN cohort c ON c.id=f.lead_id
                  WHERE f.status='pending' AND f.due_at>=:at ORDER BY f.due_at,f.id LIMIT 5""")
    recent = r.rows("""SELECT a.id,a.lead_id,a.kind,a.detail,a.created_at,c.name FROM activities a JOIN cohort c ON c.id=a.lead_id
                  ORDER BY a.created_at DESC,a.id DESC LIMIT 8""")
    start = r.end - timedelta(days=55)
    daily = r.rows(
        """SELECT business_day(created_at) day,count(*) n FROM cohort WHERE business_day(created_at)
        BETWEEN :first AND :last GROUP BY day""",
        first=start.isoformat(),
        last=r.end.isoformat(),
    )
    weeks = [{"date": (start + timedelta(weeks=i)).isoformat(), "count": 0} for i in range(8)]
    for row in daily:
        weeks[(date.fromisoformat(row["day"]) - start).days // 7]["count"] += row["n"]
    age = r.counts(f"""SELECT CASE WHEN {AGE}<8 THEN '0–7 days' WHEN {AGE}<31 THEN '8–30 days' ELSE '31+ days' END label,
        count(*) n FROM cohort c WHERE {OPEN} GROUP BY label""")
    months = [month_start(r.end, i).isoformat()[:7] for i in range(-11, 1)]
    monthly = {
        x["month"]: x
        for x in r.rows(
            """SELECT substr(business_day(closed_at),1,7) month,count(*) won,
        coalesce(sum(won_value),0) confirmed_value FROM cohort WHERE status='Won' AND closed_at IS NOT NULL AND
        substr(business_day(closed_at),1,7) BETWEEN :first AND :last GROUP BY month""",
            first=months[0],
            last=months[-1],
        )
    }
    return {
        "summary": summary,
        "team": teams,
        "top": top,
        "agenda": agenda,
        "recent": recent,
        "age": age,
        "trend": weeks,
        "stages": {s: stages.get(s, 0) for s in STAGES},
        "categories": {c: cats.get(c, 0) for c in CATEGORIES},
        "monthly": [monthly.get(m, {"month": m, "won": 0, "confirmed_value": 0}) for m in months],
        "definitions": METRICS,
        "as_of": r.params["at"],
        "basis": r.basis,
        "timezone": r.policy["timezone"],
    }


@bp.get("/api/reports/records")
def record_list():
    r = Report(request.args)
    metric = request.args.get("metric", "total")
    sql, params = r.records(metric)
    try:
        offset = int(request.args.get("offset", 0))
        limit = int(request.args.get("limit", 100))
        if not 0 <= offset < 2**31 or not 1 <= limit <= 500:
            raise ValueError()
    except ValueError:
        abort(400, "Choose a valid report page.")
    total = r.query("SELECT count(*) FROM (" + sql + ")", **params).fetchone()[0]
    return {
        "items": r.rows(sql + " LIMIT :page OFFSET :skip", page=limit, skip=offset, **params),
        "total": total,
        "more": offset + limit < total,
        "offset": offset,
        "metric": metric,
        "definition": METRICS[metric],
    }


def safe_cell(value):
    if not isinstance(value, str):
        return value
    text = re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f]", "", value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


@bp.get("/api/reports/export")
def export():
    fmt = request.args.get("format", "csv")
    if fmt not in ("csv", "xlsx"):
        abort(400, "Choose CSV or XLSX.")
    r = Report(request.args)
    metric = request.args.get("metric", "total")
    sql, params = r.records(metric)
    unit = "Estimated value (PKR)"
    if metric in ("won", "confirmed_value", "monthly"):
        unit = "Confirmed value (PKR)"
    elif metric in ("proposals", "awaiting"):
        unit = "Proposed price (PKR)"
    elif metric in ("pending", "upcoming", "overdue", "completed", "failed"):
        unit = "Value (not applicable)"
    elif metric in ("response", "age"):
        unit = "Hours" if metric == "response" else "Days"
    headers = ["Record ID", "Lead ID", "Contact", "Company", "Status", "Event time (UTC)", unit]
    headers.extend(
        ["Category", "Priority", "Score", "Capacity (kW)", "Classification confidence", "Representative"]
    )
    target = io.BytesIO()
    if fmt == "csv":
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(headers)
        for row in r.query(sql, **params):
            writer.writerow([safe_cell(v) for v in row])
        target.write(stream.getvalue().encode("utf-8-sig"))
        mime = "text/csv"
    else:
        book = Workbook(write_only=True)
        sheet = book.create_sheet("Report")
        sheet.append(headers)
        for row in r.query(sql, **params):
            sheet.append([safe_cell(v) for v in row])
        book.save(target)
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    r.conn.commit()
    audit("report.export", f"{metric} / {fmt.upper()}")
    target.seek(0)
    return send_file(target, mimetype=mime, as_attachment=True, download_name=f"skywave-{metric}.{fmt}")
