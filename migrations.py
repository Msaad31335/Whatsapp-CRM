"""Transactional SQLite schema upgrades with a verified snapshot of each existing workspace."""

import logging
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import secrets
import sqlite3

from core import now

VERSION = 1
LOG = logging.getLogger("skywave.migrations")


class TransactionalSchema:
    """Run the original bootstrap DDL without sqlite3.executescript's implicit COMMIT."""

    def __init__(self, conn):
        self.conn = conn

    def execute(self, *args):
        return self.conn.execute(*args)

    def executescript(self, sql):
        statement = ""
        for char in sql:
            statement += char
            if char == ";" and sqlite3.complete_statement(statement):
                self.conn.execute(statement)
                statement = ""
        if statement.strip():
            self.conn.execute(statement)


def verify(conn):
    if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise ValueError("The database failed its integrity check.")
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("The database contains invalid foreign keys.")


def snapshot(path):
    destination = path.parent / "migration-backups"
    destination.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = destination / f"{path.stem}-before-v{VERSION}-{stamp}-{secrets.token_hex(4)}.sqlite3"
    with output.open("xb"):
        pass
    try:
        with (
            closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(output)) as target,
        ):
            source.backup(target)
            verify(target)
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    return output


def check_version_record(conn):
    table = conn.execute(
        "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='schema_migrations'"
    ).fetchone()
    if (
        not table
        or not conn.execute("SELECT 1 FROM schema_migrations WHERE version=?", (VERSION,)).fetchone()
    ):
        raise ValueError("The database version and migration ledger disagree. Restore a verified snapshot.")


def upgrade(conn):
    """Recheck version under a write lock so web and worker can start together."""
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    if current > VERSION:
        raise ValueError("This database requires a newer SkyWave application.")
    if current == VERSION:
        check_version_record(conn)
        return
    if conn.in_transaction:
        raise RuntimeError("A schema upgrade requires a fresh database transaction.")
    import core
    import crm
    import automation

    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        current_locked = conn.execute("PRAGMA user_version").fetchone()[0]
        if current_locked > VERSION:
            raise ValueError("This database requires a newer SkyWave application.")
        if current_locked == VERSION:
            check_version_record(conn)
            conn.commit()
            return
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        backup = None
        demo_marker_only = (
            tables == {"app_settings"} and conn.execute("SELECT key,value FROM app_settings").fetchall()
        )
        fresh_demo = bool(
            demo_marker_only
            and len(demo_marker_only) == 1
            and tuple(demo_marker_only[0]) == ("skywave_local_demo_v1", "1")
        )
        if tables:
            if not fresh_demo and not {
                "users",
                "app_settings",
                "leads",
                "proposals",
                "followups",
                "messages",
            }.issubset(tables):
                raise ValueError("The selected file is not a complete SkyWave workspace.")
            path = Path(conn.execute("PRAGMA database_list").fetchone()[2]).resolve()
            backup = snapshot(path)
            LOG.info("Verified pre-upgrade snapshot %s", backup.name)
        if not tables or fresh_demo:
            ddl = TransactionalSchema(conn)
            for module in (core, crm, automation):
                module.init_schema(ddl)
        crm.migrate_crm(conn)
        automation.migrate_automation(conn)
        conn.execute(
            "CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY,applied_at TEXT NOT NULL,backup_file TEXT)"
        )
        verify(conn)
        conn.execute(
            "INSERT INTO schema_migrations VALUES(?,?,?)", (VERSION, now(), backup.name if backup else None)
        )
        conn.execute(f"PRAGMA user_version={VERSION}")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON")
