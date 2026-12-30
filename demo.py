"""Populate a dedicated local demo database with fictional sales records."""

import os
import random
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from accounts import create_user
from core import db
from policy import settings
from crm import create_lead, stamp


MARKER = "skywave_local_demo_v1"
TEAM = (
    ("Amina Farooq", "demo@skywave.example", "admin"),
    ("Saad Iqbal", "saad@skywave.example", "sales"),
    ("Hira Malik", "hira@skywave.example", "sales"),
    ("Hamza Qureshi", "hamza@skywave.example", "sales"),
    ("Zoya Ahmed", "zoya@skywave.example", "manager"),
)
GIVEN = (
    "Areeba",
    "Bilal",
    "Daniyal",
    "Eman",
    "Farah",
    "Hamid",
    "Iqra",
    "Junaid",
    "Kiran",
    "Mariam",
    "Nadia",
    "Omar",
    "Rida",
    "Saif",
    "Taha",
    "Uzma",
    "Zain",
    "Yusra",
)
SURNAMES = (
    "Ashraf",
    "Basit",
    "Dar",
    "Fahim",
    "Gul",
    "Hameed",
    "Ismail",
    "Khalid",
    "Latif",
    "Mirza",
    "Naeem",
    "Parvez",
    "Rauf",
    "Shah",
    "Tariq",
    "Waheed",
)
PREFIXES = (
    "Neelam",
    "Saffron",
    "Mehrabad",
    "Ravi",
    "Kohsar",
    "Jasmine",
    "Bluebird",
    "Sitara",
    "Marigold",
    "Juniper",
    "Kiran",
    "Sundar",
    "Chinar",
    "Cedar",
    "Eastgate",
    "Northline",
)
PROJECTS = {
    "Industrial": (
        ("Textile Works", "Roof-mounted array for two textile production halls."),
        ("Cold Storage", "Offset daytime compressor loads in a temperature-controlled warehouse."),
        ("Ceramics", "Size generation against a three-shift manufacturing baseline."),
        ("Food Processing", "Evaluate the usable production-floor roof area and switchgear."),
    ),
    "Commercial": (
        ("Trade Centre", "Metered daytime use across a multi-tenant commercial building."),
        ("Medical Centre", "Plan rooftop generation around hospital backup requirements."),
        ("Learning Campus", "Cover teaching blocks and the administration office."),
        ("Hospitality Group", "Assess daytime consumption at the main hotel."),
    ),
    "Residential": (
        ("", "A roof assessment and battery backup for evening household use."),
        ("", "Review monthly electricity bills and available rooftop space."),
    ),
    "Small business": (
        ("Bakery", "Offset daytime ovens and refrigeration at the neighborhood bakery."),
        ("Design Studio", "Review the roof layout for a small design office."),
        ("Grocery", "Daytime cooling and lighting for the family grocery store."),
        ("Workshop", "A compact rooftop system for a local workshop."),
    ),
}
INTAKE = (4, 7, 6, 10, 8, 13, 10, 14)


def demo_database():
    base = Path(os.environ.get("SKYWAVE_DATA_DIR", Path(__file__).resolve().parent / "instance")).resolve()
    base.mkdir(parents=True, exist_ok=True)
    path = base / "demo.sqlite3"
    production = base / "skywave.sqlite3"
    if path.is_symlink() or (path.exists() and production.exists() and path.samefile(production)):
        raise ValueError("The demo database must be a separate local file.")
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables:
            conn.execute("CREATE TABLE app_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            conn.execute("INSERT INTO app_settings VALUES(?,?)", (MARKER, "1"))
        elif (
            "app_settings" not in tables
            or not conn.execute(
                "SELECT 1 FROM app_settings WHERE key=? AND value='1'", (MARKER,)
            ).fetchone()
        ):
            raise ValueError(
                "The existing demo.sqlite3 is unmarked. Choose a separate SKYWAVE_DATA_DIR for this demo."
            )
    return path


def stage_for(age, rng):
    if age < 6:
        return rng.choice(("New Lead", "New Lead", "Contacted", "Proposal Sent", "Follow-up"))
    if age < 21:
        return rng.choice(("New Lead", "Contacted", "Proposal Sent", "Follow-up", "Negotiation", "Won"))
    return rng.choice(("Lost", "Won", "Won", "Negotiation", "Follow-up", "Proposal Sent", "Contacted"))


def add_demo_history(conn, lead, index, created, start_time, rng):
    lid, uid = lead["id"], lead["owner_id"]
    stage = lead["status"]
    span = (start_time - created).total_seconds()
    activity_time = created + timedelta(seconds=int(span * rng.uniform(0.35, 0.94)))
    sent = created + timedelta(seconds=int(span * 0.3))
    updated = created if stage == "New Lead" else activity_time
    contacted = stamp(created + timedelta(seconds=int(span * 0.12))) if stage != "New Lead" else None
    replied = stamp(activity_time) if stage in ("Won", "Lost", "Negotiation") else None
    outbound = None if stage == "New Lead" else (contacted if stage == "Contacted" else stamp(sent))
    closed = stamp(activity_time) if stage in ("Won", "Lost") else None
    conn.execute(
        """UPDATE leads SET created_at=?,updated_at=?,closed_at=?,initial_contact_at=?,last_outbound_at=?,
                    last_response_at=? WHERE id=?""",
        (stamp(created), stamp(updated), closed, contacted, outbound, replied, lid),
    )
    conn.execute("UPDATE stage_history SET occurred_at=? WHERE lead_id=?", (stamp(updated), lid))
    conn.execute("UPDATE consent_history SET created_at=? WHERE lead_id=?", (stamp(created), lid))
    conn.execute("UPDATE activities SET created_at=? WHERE lead_id=?", (stamp(created), lid))
    if stage == "New Lead":
        return
    proposal = None
    if stage != "Contacted":
        state = {"Won": "Accepted", "Lost": "Rejected", "Negotiation": "Responded"}.get(
            stage, "Awaiting response"
        )
        proposal = conn.execute(
            """INSERT INTO proposals
            (lead_id,title,capacity_kw,equipment,amount,notes,sent_at,status,updated_at,sent_by,sending_channel)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                lid,
                f"{lead['capacity_kw']:g} kW rooftop installation",
                lead["capacity_kw"],
                "Mono PV modules, string inverter, mounting rails and AC protection.",
                lead["estimated_value"],
                "Final equipment layout subject to site assessment.",
                stamp(sent),
                state,
                stamp(activity_time),
                uid,
                "Email",
            ),
        ).lastrowid
        conn.execute(
            "INSERT INTO activities(lead_id,user_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
            (lid, uid, "Proposal sent", "Shared the rooftop installation proposal.", stamp(sent)),
        )
    note = {
        "Contacted": "Completed the initial requirements call and requested a recent energy bill.",
        "Follow-up": "Reviewed outstanding questions for the next proposal follow-up.",
        "Proposal Sent": "Shared the proposal and confirmed the customer's preferred contact time.",
        "Negotiation": "Customer requested a technical call to review the proposed equipment.",
        "Won": "Customer confirmed the project. Site survey handover is ready.",
        "Lost": "Customer postponed the project after reviewing the proposal.",
    }[stage]
    conn.execute(
        "INSERT INTO activities(lead_id,user_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
        (lid, uid, "Sales update", note, stamp(activity_time)),
    )
    if stage in ("Negotiation", "Won", "Lost"):
        reply = {
            "Negotiation": "Can we arrange a site visit to discuss the design?",
            "Won": "We have accepted the proposal. Please arrange a site survey.",
            "Lost": "Thank you. We have decided to postpone this project.",
        }[stage]
        conn.execute(
            "INSERT INTO messages(lead_id,direction,channel,body,created_at) VALUES(?,'inbound','manual',?,?)",
            (lid, reply, stamp(activity_time)),
        )
        if stage == "Negotiation" and index % 2 == 0:
            conn.execute(
                "INSERT INTO notifications(lead_id,title,body,created_at) VALUES(?,?,?,?)",
                (lid, "Customer requested a site visit", reply, stamp(activity_time)),
            )
        return
    if not lead["wa_opt_in"]:
        return
    if index % 4 == 0:
        body = f"Hello {lead['name'].split()[0]}, may we arrange a time to discuss your solar requirements?"
        conn.execute("UPDATE leads SET last_outbound_at=? WHERE id=?", (stamp(activity_time), lid))
        job = conn.execute(
            """INSERT INTO followups(lead_id,proposal_id,due_at,channel,status,delivery_status,
            attempts,completed_at,body,created_at) VALUES(?,?,?,'outbox','completed','local',1,?,?,?)""",
            (lid, proposal, stamp(activity_time), stamp(activity_time), body, stamp(sent)),
        ).lastrowid
        conn.execute(
            """INSERT INTO messages(lead_id,followup_id,direction,channel,body,created_at)
                        VALUES(?,?,'outbound','outbox',?,?)""",
            (lid, job, body, stamp(activity_time)),
        )
    elif index % 11 == 0:
        reason = "Simulated delivery issue. The account owner is reviewing the contact information."
        conn.execute(
            """INSERT INTO followups(lead_id,proposal_id,due_at,channel,status,delivery_status,attempts,error,created_at)
                        VALUES(?,?,?,'outbox','failed','failed',1,?,?)""",
            (lid, proposal, stamp(activity_time), reason, stamp(sent)),
        )
        conn.execute(
            "INSERT INTO notifications(lead_id,title,body,created_at) VALUES(?,?,?,?)",
            (lid, "Follow-up needs review", reason, stamp(activity_time)),
        )
    else:
        due = start_time + timedelta(hours=1 + (index * 7) % 117)
        conn.execute(
            "INSERT INTO followups(lead_id,proposal_id,due_at,channel,created_at) VALUES(?,?,?,'outbox',?)",
            (lid, proposal, stamp(due), stamp(activity_time)),
        )


def seed_demo():
    """Run once in the demo app context. User edits survive subsequent starts."""
    conn = db()
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM app_settings WHERE key=? AND value='1'", (MARKER,)).fetchone():
            raise ValueError("Demo seeding requires a dedicated demo database.")
        if conn.execute("SELECT 1 FROM app_settings WHERE key='demo_seeded'").fetchone():
            return
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise ValueError("The demo database already contains unmarked staff records.")
        people = [create_user(name, email, role, secrets.token_urlsafe(32)) for name, email, role in TEAM]
        rng = random.Random(2418)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        local_now = now.astimezone(ZoneInfo(settings(conn)["timezone"]))
        first = local_now.replace(hour=0, minute=0, second=0) - timedelta(days=55)
        options = [
            ("Industrial", 0.18),
            ("Commercial", 0.28),
            ("Residential", 0.38),
            ("Small business", 0.16),
        ]
        ranges = {
            "Industrial": (90, 450),
            "Commercial": (20, 120),
            "Residential": (3, 18),
            "Small business": (7, 30),
        }
        cats, weights = zip(*options)
        names = [(first_name, surname) for first_name in GIVEN for surname in SURNAMES]
        rng.shuffle(names)
        index = 0
        for week, count in enumerate(INTAKE):
            for offset in range(count):
                created = first + timedelta(
                    weeks=week,
                    days=int(7 * offset / count),
                    hours=rng.randrange(3, 13),
                    minutes=rng.randrange(60),
                )
                created = created.astimezone(timezone.utc)
                if created > now:
                    created = now - timedelta(minutes=offset + 1)
                age = (now - created).days
                stage = stage_for(age, rng)
                category = rng.choices(cats, weights=weights)[0]
                suffix, needs = rng.choice(PROJECTS[category])
                company = f"{PREFIXES[index % len(PREFIXES)]} {suffix}" if suffix else ""
                capacity = rng.randint(*ranges[category])
                if category == "Industrial":
                    capacity = round(capacity / 10) * 10
                name = " ".join(names[index])
                # 202-555-0100 through 0199 are fictional US example numbers.
                estimate = capacity * rng.randint(73, 86) * 1000
                lead = create_lead(
                    {
                        "name": name,
                        "company": company,
                        "email": f"lead{index + 1:02}@example.invalid",
                        "phone": f"+120255501{index:02}",
                        "category": category,
                        "status": stage,
                        "estimated_value": estimate,
                        "capacity_kw": capacity,
                        "won_value": round(estimate * 0.98) if stage == "Won" else None,
                        "lost_reason": "Customer postponed the project" if stage == "Lost" else "",
                        "requirements": needs,
                        "monthly_kwh": int(capacity * rng.uniform(90, 154)),
                        "wa_opt_in": index % 8 != 3,
                    },
                    people[1 + index % 4],
                )
                add_demo_history(conn, lead, index, created, now, rng)
                index += 1
        conn.execute("""UPDATE followups SET context_at=coalesce(
                     (SELECT sent_at FROM proposals p WHERE p.id=followups.proposal_id),
                     (SELECT initial_contact_at FROM leads l WHERE l.id=followups.lead_id),created_at)
                     WHERE context_at IS NULL""")
        conn.execute("INSERT INTO app_settings VALUES('demo_seeded',?)", (stamp(now),))
        conn.execute(
            "INSERT INTO audit_log(action,detail,created_at) VALUES(?,?,?)",
            ("Demo initialized", f"Created {index} fictional sales opportunities.", stamp(now)),
        )
