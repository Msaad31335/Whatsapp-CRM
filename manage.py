"""SkyWave Energy CRM administration, local demo and application server."""

import argparse
import getpass
import logging
import json
import os
import sqlite3
import sys
import threading
from contextlib import closing
from pathlib import Path

from waitress import serve

from accounts import create_user
from app import create_app
from core import audit, db
from demo import MARKER, demo_database, seed_demo
from followup_worker import run_once
from service_logging import configure
from migrations import verify, VERSION


LOG = logging.getLogger("skywave")


def production_app():
    directory = Path(os.environ.get("SKYWAVE_DATA_DIR", Path(__file__).resolve().parent / "instance"))
    database = directory / "skywave.sqlite3"
    if database.exists():
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            has_settings = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_settings'"
            ).fetchone()
            if (
                has_settings
                and conn.execute("SELECT 1 FROM app_settings WHERE key=?", (MARKER,)).fetchone()
            ):
                raise ValueError(
                    "The production database path contains a demo database. Select the live data directory."
                )
    return create_app({"DATABASE": str(database), "DEMO": False})


def demo_app():
    os.environ["WHATSAPP_MODE"] = "outbox"
    os.environ["OLLAMA_MODEL"] = ""
    for name in (
        "WHATSAPP_ACCESS_TOKEN",
        "WHATSAPP_APP_SECRET",
        "WHATSAPP_VERIFY_TOKEN",
        "WHATSAPP_PHONE_NUMBER_ID",
    ):
        os.environ.pop(name, None)
    app = create_app(
        {
            "DATABASE": str(demo_database()),
            "DEMO": True,
            "SECRET_KEY": None,
            "TRUSTED_HOSTS": ["127.0.0.1", "localhost"],
            "SESSION_COOKIE_NAME": "skywave_demo",
            "SESSION_COOKIE_SECURE": False,
        }
    )
    with app.app_context():
        seed_demo()
    return app


def worker_loop(app, stopped, interval=12):
    with app.app_context():
        while not stopped.is_set():
            try:
                processed = run_once()
                if processed:
                    LOG.info("Processed %d due follow-up(s).", processed)
                if processed == 100:
                    continue
            except Exception:
                LOG.exception("Follow-up worker failed during this poll")
            stopped.wait(interval)


def run_server(app, host, port, worker=True):
    stopped = threading.Event()
    thread = None
    if worker:
        thread = threading.Thread(
            target=worker_loop, args=(app, stopped), name="skywave-followups", daemon=True
        )
        thread.start()
    try:
        LOG.info("SkyWave CRM listening at http://%s:%d", host, port)
        serve(
            app,
            host=host,
            port=port,
            threads=6,
            expose_tracebacks=False,
            max_request_body_size=app.config["MAX_CONTENT_LENGTH"] + 65536,
        )
    finally:
        stopped.set()
        if thread:
            thread.join(timeout=15)


def initialize_admin(app, name, email):
    with app.app_context():
        conn = db()
        if conn.execute("SELECT 1 FROM users WHERE active=1 AND role='admin' LIMIT 1").fetchone():
            raise ValueError("An active administrator exists. Use Team in the CRM to manage staff.")
        name = name or input("Administrator name: ").strip()
        email = email or input("Administrator email: ").strip()
        password = getpass.getpass("Administrator password (12+ characters): ")
        if password != getpass.getpass("Confirm password: "):
            raise ValueError("The passwords differ.")
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM users WHERE active=1 AND role='admin' LIMIT 1").fetchone():
                raise ValueError("An administrator has already been created.")
            uid = create_user(name, email, "admin", password)
            audit("Bootstrapped administrator", f"Staff #{uid}")
        print("Administrator created. Run 'python manage.py serve' to start the CRM.")


def backup(app, destination):
    path = Path(destination).expanduser().resolve()
    source = Path(app.config["DATABASE"]).resolve()
    if path == source:
        raise ValueError("Choose a new path for the backup.")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation also protects symlink destinations and concurrent backups.
    with path.open("xb"):
        pass
    try:
        with app.app_context(), closing(sqlite3.connect(path)) as output:
            db().backup(output, pages=128)
            if output.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("The backup failed its database integrity check.")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    print(f"Verified backup saved to {path}")


def check_backup(source, restore_directory=None):
    source = Path(source).resolve(strict=True)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as saved:
        verify(saved)
        if saved.execute("PRAGMA user_version").fetchone()[0] > VERSION:
            raise ValueError("Use a newer version of SkyWave to restore this snapshot.")
        tables = {row[0] for row in saved.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if not {"users", "leads", "proposals", "followups", "messages", "app_settings"}.issubset(tables):
            raise ValueError("This is not a complete SkyWave CRM snapshot.")
        if restore_directory is not None:
            if saved.execute("SELECT 1 FROM app_settings WHERE key=?", (MARKER,)).fetchone():
                raise ValueError("A demo snapshot cannot be restored as a company workspace.")
            destination = Path(restore_directory).resolve()
            destination.mkdir(parents=True, exist_ok=True)
            if any(destination.iterdir()):
                raise ValueError("Restore requires an empty destination directory.")
            target = destination / "skywave.sqlite3"
            with target.open("xb"):
                pass
            try:
                with closing(sqlite3.connect(target)) as restored:
                    saved.backup(restored)
                    verify(restored)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
            print(
                f"Restored and verified {target}. Start a separate web process with --no-worker to inspect it."
            )
        else:
            print("Snapshot integrity, foreign keys and CRM tables verified.")


def port_number(value):
    try:
        number = int(value)
    except ValueError:
        number = 0
    if not 1 <= number <= 65535:
        raise argparse.ArgumentTypeError("Choose a TCP port from 1 to 65535.")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="Start a loopback-only sample workspace and its worker.")
    demo.add_argument("--port", type=port_number, default=8787)
    admin = commands.add_parser("init-admin", help="Create the first production administrator.")
    admin.add_argument("--name")
    admin.add_argument("--email")
    server = commands.add_parser("serve", help="Start the production CRM and its follow-up worker.")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=port_number, default=8000)
    server.add_argument("--no-worker", action="store_true", help="Use a separate worker process.")
    worker = commands.add_parser("worker", help="Start a standalone production worker.")
    worker.add_argument("--once", action="store_true", help="Process up to 100 due follow-ups, then exit.")
    snap = commands.add_parser("backup", help="Create a verified SQLite backup of the production CRM.")
    snap.add_argument("--output", required=True)
    commands.add_parser(
        "worker-health", help="Print queue health and exit nonzero if the heartbeat is stale."
    )
    inspect = commands.add_parser(
        "verify-backup", help="Check snapshot integrity without starting the CRM."
    )
    inspect.add_argument("--input", required=True)
    restore = commands.add_parser(
        "restore", help="Restore a verified company snapshot into an empty directory."
    )
    restore.add_argument("--input", required=True)
    restore.add_argument("--directory", required=True)
    args = parser.parse_args(argv)
    configure()
    try:
        if args.command == "demo":
            run_server(demo_app(), "127.0.0.1", args.port)
            return 0
        if args.command in {"verify-backup", "restore"}:
            check_backup(args.input, getattr(args, "directory", None))
            return 0
        app = production_app()
        if args.command == "worker-health":
            from automation_rules import queue_health

            with app.app_context():
                health = queue_health(db())
            print(json.dumps(health))
            return 0 if health["healthy"] else 1
        if args.command == "init-admin":
            initialize_admin(app, args.name, args.email)
        elif args.command == "backup":
            backup(app, args.output)
        elif args.command == "serve":
            with app.app_context():
                if not db().execute("SELECT 1 FROM users WHERE active=1 AND role='admin'").fetchone():
                    raise ValueError(
                        "Create the first administrator with 'python manage.py init-admin' before serving."
                    )
            run_server(app, args.host, args.port, not args.no_worker)
        elif args.once:
            with app.app_context():
                LOG.info("Processed %d due follow-up(s).", run_once())
        else:
            worker_loop(app, threading.Event())
        return 0
    except (ValueError, OSError, sqlite3.Error, EOFError) as exc:
        print(f"SkyWave: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
