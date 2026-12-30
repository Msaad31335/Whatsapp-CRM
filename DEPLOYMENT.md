# Deploying SkyWave on a single host

The supplied configuration runs the web server and follow-up worker against one persistent SQLite directory. The local Windows launcher remains supported. This release has not been deployed to a public server. See [test evidence](TEST_REPORT.md) before commissioning infrastructure.

## Windows or Linux without containers

Install the pinned packages, select an access-controlled data directory, initialize the first administrator and start the server. PowerShell examples below assume a project-local virtual environment. On Linux substitute `.venv/bin/python`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
$env:SKYWAVE_DATA_DIR = 'C:\ProgramData\SkyWave\crm'
$env:WHATSAPP_MODE = 'outbox'
.\.venv\Scripts\python.exe manage.py init-admin
.\.venv\Scripts\python.exe manage.py serve --host 127.0.0.1 --port 8000 --no-worker
```

In a second shell with the same data directory and environment run `.\.venv\Scripts\python.exe manage.py worker`. For a single supervised process, `manage.py serve` includes the worker. Run services under a dedicated account, capture stdout/stderr and configure restart on failure. Workstations can continue using `manage.py demo` on loopback port 8787.

## Container deployment

Install Docker Engine or Docker Desktop with Compose v2 on the target host. Run in a dedicated checkout. Copy `.env.example` to `.env` once and restrict access to the resulting file. The local Python CLI reads process environment variables. Compose supplies its environment from `.env`.

```powershell
Copy-Item -LiteralPath .env.example -Destination .env
docker compose config --quiet
docker compose build
docker compose run --rm --no-deps web python manage.py init-admin
docker compose up -d
docker compose ps
docker compose logs --tail 50 web worker
```

The **skywave-data** named volume is mounted at `/var/lib/skywave` in both services. The runtime user is UID/GID 10001. The application root is read-only, a bounded temporary directory accommodates uploads, and containers drop Linux capabilities. The web port is bound to host loopback. The image installs versions from `requirements.lock`. The Dockerfile pins the official Python multi-platform manifest by digest. Review and deliberately update that digest when applying base-image fixes.

Existing company workspaces should be imported through a verified database backup. Bootstrap a new administrator only for a new database. Keep the old application and snapshot together as the rollback pair.

## HTTPS and host validation

Place a TLS reverse proxy in front of the loopback listener. Use a real DNS name and certificate on the production host. An example Caddy configuration for a host-installed proxy is:

```caddyfile
crm.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Replace the example domain. Set `SKYWAVE_TRUSTED_HOSTS=crm.example.com` and `SKYWAVE_HTTPS=1` in both service environments, then restart the services. Loopback remains allowed for health checks. The proxy must pass the original Host header and unmodified webhook body/signature. Keep inbound access restricted to the proxy's TLS endpoint. Restrict database and backup access at the filesystem level. For a loopback-only HTTP evaluation, leave `SKYWAVE_HTTPS=0`.

## Upgrade, health and recovery

1. Record an operator backup before an upgrade. Stop the old web and worker processes. Running different schema versions against the same database is unsupported.
2. Start the upgraded application. Schema version 1 takes a verified pre-change copy of an existing database in its sibling `migration-backups` directory, performs the migration transaction and records the version. A failed migration rolls back. Retain the snapshot until the upgrade and restore drill have been verified.
3. Check `GET /health` for the web/database and run `python manage.py worker-health` for the heartbeat and queue status. A stale heartbeat exits nonzero. Settings shows the last poll, jobs due and unresolved work. Compose uses these probes independently.
4. Verify sign-in, counts, proposal metadata, attachments, assigned-record visibility and the outbox on a restored copy. Include the original operator backup and migration snapshot in the retention policy.
5. Consult [Operations](OPERATIONS.md) for restoring to a new directory and reconciling pending, delivered and unknown jobs before re-enabling dispatch.

The local app uses no external provider credentials. Commission live WhatsApp separately with a company-owned test recipient and approved templates. A healthy web process and presence of environment variables do not verify remote provider permissions or delivery.

