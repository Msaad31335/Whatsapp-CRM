# SkyWave Energy CRM

SkyWave tracks solar opportunities from spreadsheet intake to confirmed installation orders. The application runs locally with Flask, SQLite, a browser interface and a persistent follow-up worker. It supports PKR pricing, business-local reporting, versioned proposals and optional WhatsApp and Ollama integrations.

## Open the local workspace

From the project folder, run:

```powershell
.\.venv\Scripts\python.exe manage.py demo
```

Open **http://127.0.0.1:8787**. On Windows, **Start SkyWave Demo.cmd** runs the same command. A new demo includes 72 fictional leads. An existing demo retains its own records and edits. Demo messages go to the local outbox. Demo mode uses the deterministic assistant.

## Install on a new machine

Use Python 3.11 or later. No frontend build is required.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe manage.py demo
```

With uv, use `uv venv --python 3.15 .venv` and `uv pip install --python .venv\Scripts\python.exe -r requirements.lock`. On macOS or Linux use `.venv/bin/python`. The company workspace uses a separate database and requires an administrator account.

```powershell
.\.venv\Scripts\python.exe manage.py init-admin
.\.venv\Scripts\python.exe manage.py serve
```

Sign in at **http://127.0.0.1:8000** and provision staff under **Team**. Before exposing the company workspace, follow the HTTPS, persistent-storage and backup instructions in [Deployment](DEPLOYMENT.md).

## Walk through Phase 1

1. Open spreadsheet import, select [the 20-contact workbook](examples/phase1-mixed-leads.xlsx), review its header mapping, and preview the classifications and scores. Confirm the import. On a repeated upload, inspect the row outcomes and rejected CSV in import history. The [expected ranking](examples/phase1-expected-ranking.csv) applies to the workbook's leads under default policy.
2. Open a lead and inspect the classification evidence and score. Create a lead with a name and email but no company, business type or requirements to exercise the low-confidence review queue. Apply a category and save it. A manager can enter a tier or priority override with a business reason.
3. Use a fictional lead with a phone number and recorded opt-in. Record the actual initial contact. The default creates a general follow-up two days from contact. For a timed demonstration, choose a custom instant a few minutes ahead. Check the displayed restriction on an email-only lead.
4. Record a sent proposal with capacity, PKR price, equipment, channel, actual sending time and [the fictional PDF for Mira Saleem](examples/phase1-sample-proposal.pdf). The default proposal reminder is three days after dispatch. Create a revision. Inspect the old version, its cancelled reminder and the new version's number and attachment.
5. Log a reply and associate it with a specific proposal or the general enquiry. Open the conversation assistant, choose a language and review its suggested response. In demo mode, queue a manual reply within the simulated service window. Enable approval in Settings to exercise the manager's approval action.
6. Record a customer opt-out and inspect the consent history and cancelled outreach. Close a won opportunity with its confirmed amount, or record the reason for a loss. Reopening requires a reason and appropriate permissions.
7. Open Reports. Change the date basis, category, representative and stage, open underlying records, and download CSV or Excel. Under Settings test pause/resume, ranking policy, working hours and approval. Use a test workspace for policy changes.

## Verification and engineering handover

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe tests\browser_smoke.py
.\.venv\Scripts\python.exe tests\browser_smoke.py --mobile
```

The browser harness uses installed Edge, Chrome or Chromium. Set `BROWSER_PATH` to an executable if necessary. Tests create disposable databases and use local or simulated provider responses.

| Document | Use |
| --- | --- |
| [Architecture](ARCHITECTURE.md) | Domain model, transactions, security, ranking and delivery guarantees |
| [Operations](OPERATIONS.md) | Worker policy, credentials, opt-out handling, backups and reconciliation |
| [Deployment](DEPLOYMENT.md) | Single-host Windows and container startup, HTTPS and health probes |
| [Implementation report](IMPLEMENTATION_REPORT.md) | Delivered files, APIs, migrations, demonstrations and limits |
| [Test report](TEST_REPORT.md) | Executed checks and external verification boundaries |
| [Requirements traceability](REQUIREMENTS_TRACEABILITY.md) | Requirement-to-code and verification mapping |
| [Plan](IMPLEMENTATION_PLAN.md) and [changelog](CHANGELOG.md) | Pre-change review and release history |

