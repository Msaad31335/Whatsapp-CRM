"""CRM schema version upgrade. The coordinator owns backup and transaction boundaries."""

from ranking import DEFAULTS, recalculate


def migrate_crm(conn):
    columns = {row[1] for row in conn.execute("PRAGMA table_info(leads)")}
    additions = {
        "business_type": "TEXT NOT NULL DEFAULT ''",
        "classification_confidence": "TEXT NOT NULL DEFAULT 'Low'",
        "classification_reason": "TEXT NOT NULL DEFAULT ''",
        "override_reason": "TEXT NOT NULL DEFAULT ''",
        "rank_tier_override": "INTEGER CHECK(rank_tier_override BETWEEN 1 AND 3)",
        "initial_contact_at": "TEXT",
        "last_response_at": "TEXT",
        "last_outbound_at": "TEXT",
        "closed_at": "TEXT",
        "won_value": "REAL CHECK(won_value >= 0)",
        "lost_reason": "TEXT NOT NULL DEFAULT ''",
    }
    for field, definition in additions.items():
        if field not in columns:
            conn.execute(f"ALTER TABLE leads ADD COLUMN {field} {definition}")
    # Preserve IDs used by existing follow-ups. Foreign keys are disabled by the coordinator.
    if "version" not in {row[1] for row in conn.execute("PRAGMA table_info(proposals)")}:
        conn.execute("""CREATE TABLE proposals_phase1 (
            id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id),
            title TEXT NOT NULL, capacity_kw REAL NOT NULL DEFAULT 0, equipment TEXT NOT NULL DEFAULT '',
            amount REAL NOT NULL, notes TEXT NOT NULL DEFAULT '', sent_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Awaiting response' CHECK(status IN
                ('Awaiting response','Responded','Accepted','Rejected','Superseded')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
            number TEXT UNIQUE, version INTEGER NOT NULL DEFAULT 1 CHECK(version>=1),
            revision_of INTEGER UNIQUE REFERENCES proposals(id), sent_by INTEGER REFERENCES users(id),
            installation_requirements TEXT NOT NULL DEFAULT '', sending_channel TEXT NOT NULL DEFAULT 'Unrecorded'
        )""")
        conn.execute("""INSERT INTO proposals_phase1(id,lead_id,title,capacity_kw,equipment,amount,notes,sent_at,status,updated_at,number)
            SELECT id,lead_id,title,capacity_kw,equipment,amount,notes,sent_at,status,updated_at,'SW-'||printf('%06d',id) FROM proposals""")
        conn.execute("DROP TABLE proposals")
        conn.execute("ALTER TABLE proposals_phase1 RENAME TO proposals")
    statements = (
        """CREATE TABLE IF NOT EXISTS stage_history(id INTEGER PRIMARY KEY,lead_id INTEGER NOT NULL REFERENCES leads(id),
            from_stage TEXT,to_stage TEXT NOT NULL,reason TEXT NOT NULL DEFAULT '',user_id INTEGER REFERENCES users(id),
            occurred_at TEXT NOT NULL,won_value REAL,lost_reason TEXT NOT NULL DEFAULT '')""",
        """CREATE TABLE IF NOT EXISTS proposal_history(id INTEGER PRIMARY KEY,proposal_id INTEGER NOT NULL REFERENCES proposals(id),
            from_status TEXT,to_status TEXT NOT NULL,reason TEXT NOT NULL DEFAULT '',user_id INTEGER REFERENCES users(id),occurred_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS proposal_files(proposal_id INTEGER PRIMARY KEY REFERENCES proposals(id),
            filename TEXT NOT NULL,content BLOB NOT NULL,sha256 TEXT NOT NULL,uploaded_by INTEGER NOT NULL REFERENCES users(id),uploaded_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS imports(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),filename TEXT NOT NULL,
            imported INTEGER NOT NULL,duplicates INTEGER NOT NULL,invalid INTEGER NOT NULL,created_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS import_rejections(id INTEGER PRIMARY KEY,import_id INTEGER NOT NULL REFERENCES imports(id),
            row_number INTEGER NOT NULL,reason TEXT NOT NULL,values_json TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS proposal_lead_sent ON proposals(lead_id,sent_at)",
        "CREATE INDEX IF NOT EXISTS stage_history_lead_time ON stage_history(lead_id,occurred_at)",
        "CREATE INDEX IF NOT EXISTS stage_history_time ON stage_history(occurred_at,to_stage)",
        "CREATE INDEX IF NOT EXISTS proposal_history_time ON proposal_history(proposal_id,occurred_at)",
        "CREATE INDEX IF NOT EXISTS import_rejections_batch ON import_rejections(import_id,row_number)",
        "CREATE INDEX IF NOT EXISTS lead_review ON leads(classification_confidence,owner_id)",
        "CREATE INDEX IF NOT EXISTS lead_closed ON leads(closed_at)",
        """CREATE TRIGGER IF NOT EXISTS proposal_initial_record AFTER INSERT ON proposals BEGIN
            UPDATE proposals SET number=COALESCE(NEW.number,'SW-'||printf('%06d',NEW.id)) WHERE id=NEW.id;
            INSERT INTO proposal_history(proposal_id,to_status,user_id,occurred_at,reason) VALUES(
              NEW.id,NEW.status,NEW.sent_by,NEW.sent_at,'Proposal recorded');
        END""",
    )
    for statement in statements:
        conn.execute(statement)
    conn.execute("""INSERT INTO stage_history(lead_id,to_stage,reason,occurred_at)
        SELECT id,status,'Existing stage at migration. Earlier transitions unknown.',strftime('%Y-%m-%dT%H:%M:%SZ','now')
        FROM leads WHERE NOT EXISTS(SELECT 1 FROM stage_history WHERE lead_id=leads.id)""")
    conn.execute("""INSERT INTO proposal_history(proposal_id,to_status,reason,occurred_at)
        SELECT id,status,'Existing proposal status at migration.',updated_at FROM proposals
        WHERE NOT EXISTS(SELECT 1 FROM proposal_history WHERE proposal_id=proposals.id)""")
    conn.execute("""UPDATE leads SET last_response_at=(SELECT max(created_at) FROM messages WHERE lead_id=leads.id AND direction='inbound'),
        last_outbound_at=(SELECT max(t) FROM (SELECT max(created_at) t FROM messages WHERE lead_id=leads.id AND direction='outbound'
        UNION ALL SELECT max(sent_at) FROM proposals WHERE lead_id=leads.id))""")
    recalculate(conn, DEFAULTS)
