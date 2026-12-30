# SkyWave Energy CRM · Phase 1 implementation report

**14 December 2026 · Local Windows release · Database version 1**

The existing Flask application was upgraded in place. The local demo and worker run on loopback with the outbox. The original source archive is preserved separately. No public service, live customer delivery or external AI instance was commissioned. Use the [traceability matrix](REQUIREMENTS_TRACEABILITY.md) to locate each requirement and its checks.

## Run the application

In PowerShell, enter the project directory. The existing workspace already has a virtual environment. In a freshly extracted copy first run these two commands with Python 3.11 or later.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
```

Start the demo with `.\.venv\Scripts\python.exe manage.py demo` or double-click **Start SkyWave Demo.cmd**. With the environment active the original `python manage.py demo` command works. Open [the demo](http://127.0.0.1:8787/). It signs in locally as the demo administrator. If a session was explicitly signed out, use the demo entry button. Stop the foreground process with Ctrl+C.

For a clean acceptance run independent of an already running demo, start another PowerShell session in the same directory and use these commands. A new folder gets 72 fictional opportunities. Existing workspaces retain their edits.

```powershell
$env:SKYWAVE_DATA_DIR = Join-Path $env:TEMP ("skywave-acceptance-" + [guid]::NewGuid())
.\.venv\Scripts\python.exe manage.py demo --port 8788
```

Open [the isolated demonstration](http://127.0.0.1:8788/). Keep all test changes there. For a separate company workspace use the following commands in a fresh shell.

```powershell
$env:SKYWAVE_DATA_DIR = Join-Path $env:LOCALAPPDATA 'SkyWave\Company'
$env:WHATSAPP_MODE = 'outbox'
.\.venv\Scripts\python.exe manage.py init-admin
.\.venv\Scripts\python.exe manage.py serve --host 127.0.0.1 --port 8000
```

Create the first administrator only once. Sign in at [the company workspace](http://127.0.0.1:8000/). The server includes a worker. For separate services use `manage.py serve --no-worker` and `manage.py worker` with matching configuration. [Deployment](DEPLOYMENT.md) covers Compose, data storage, host validation, HTTPS and service supervision. [Operations](OPERATIONS.md) gives the backup, verification, restore and commissioning commands.

## Delivered functionality

| Area | Operator capability |
| --- | --- |
| Intake | Preview CSV/XLSX without writes, detect the header, remap columns, check required values, normalize phone and email, identify duplicates, inspect category and score, commit valid rows with batch outcomes and download rejected rows. No import grants consent. |
| Classification | Evidence from company, business type, requirements, kW, kWh and PKR. Four categories, configurable rules, low-confidence review, manual classification until cleared, automatic recalculation and audited changes. Confidence bands describe rule evidence. |
| Priority | Preserved numerical opportunity score and explanations, configurable component weights, Medium and High thresholds, shared tier ordering, score-led and manual modes, privileged tier and priority changes with reasons. |
| Opportunity | Seven sales stages, flexible or sequential progression, representative assignment, activity history, actual contact, last response and outbound times, lead age, next activity, confirmed win value, loss reason, reasoned reopening and cancellation on closure. |
| Proposals | Distinct number per dispatch, revisions, original document retention, employee, channel, equipment, installation requirements, capacity, PKR amount, actual timestamp, five statuses, response history, authenticated PDF preview and download. |
| Reminders | Independent general and per-proposal schedules. Default two and three days respectively. Employee presets, custom future times and explicit opt-out of scheduling. Repeated contact saves, overdue times, missing consent, closed deals, superseded versions and responses have defined outcomes. |
| Settings | Persisted global pause, approval gate, default intervals and reminder budget, sequences, working days and hours, IANA timezone, templates and assistant setting. Administrators also control classification, ranking, stage rules and shared sales reads. Reasons are audited. |
| Communications | Customer matching, signed callbacks, duplicate handling, response association and review holds, opt-out recognition in three languages, consent source and time, manual replies, verified service window, fixed template variables, local outbox, retries for explicit rate limits, receipt history and reconciliation. |
| Assistant | One lead's bounded context, localized grounded summary, intent and interest, objection, uncertainty, human handoff, next action and personalized response. The optional model chooses an allowed topic and intent. Reviewed wording and deterministic fallback constrain customer-facing content. |
| Management | Database-driven overview, business-local reporting by lead, proposal or closure date, representative, priority, category and stage. Counts, open estimates, confirmed value, conversion, follow-up outcomes, response times, aging, recent activity, team and monthly performance. Filtered record pages and CSV/XLSX downloads. |
| Security and operations | Default assigned-only reads and writes for representatives. Optional broader reads do not give edit access. Session revocation, CSRF, password hashing, login throttling, audit trail, backup-aware migration, short worker claims, heartbeat and queue health, structured logs, separate worker and web probes. |
| Browser | Responsive overview, lead directory, sales pipeline, intake and review, proposal registry, follow-ups, conversations, assistant, reports, team, settings, notifications and audit log. Loading, validation, confirmation, empty and error states. |

## Data upgrade

Opening a complete legacy database takes a verified SQLite snapshot before schema changes. A transaction upgrades the schema, validates foreign keys and integrity, records `schema_migrations` and sets `PRAGMA user_version=1`. A failed upgrade rolls back. Starting again checks the ledger. The automatic snapshot lives in `migration-backups` beside the database. Its name is recorded in the ledger.

| Table or object | Changes |
| --- | --- |
| `leads` | Added `business_type`, `classification_confidence`, `classification_reason`, `override_reason`, `rank_tier_override`, `initial_contact_at`, `last_response_at`, `last_outbound_at`, `closed_at`, `won_value` and `lost_reason`. Owner, source, priority and scoring columns are reused. Age and next activity are derived. |
| `proposals` | Rebuilt within the migration using original IDs. Added unique `number`, `version`, unique predecessor `revision_of`, `sent_by`, `installation_requirements`, `sending_channel` and Superseded. A trigger records each new proposal's number and initial history. |
| `followups` | Added `job_kind`, `context_at`, `sequence_no`, `approval_status`, `approved_by`, `approved_at`, `dispatch_at`, `requested_by`, `template_used`, `request_key` and `cancel_requested`. Manual replies and timed reminders share a queue. |
| `messages` | Added `proposal_id`, `context_kind`, `recorded_by` and `window_verified`. Receipt state is retrieved from the linked job. |
| New history and files | `stage_history`, `proposal_history`, `proposal_files` with PDF bytes and SHA-256, `imports` and `import_rejections`. |
| New operational tables | `automation_holds`, `consent_history`, `worker_health`, `whatsapp_receipts` and `schema_migrations`. The existing `app_settings` stores `business_policy_v1`. |
| Indexes | Proposal dispatch, stage and proposal history, rejection batch, classification review, closure time, reminder counts, inbound context and early receipt age. The active-reminder partial unique index and per-request uniqueness constrain duplicate work. |

The on-disk demo was rehearsed on a copy and then upgraded. All prior record keys were checked. The 92 leads and 57 proposals remain linked to the original owners, messages and follow-ups. Migration re-evaluates derived values while retaining pinned categories. It records the stage and proposal state observed at migration. Missing actual contact, confirmed value and close dates stay unknown. Existing consent is labelled as legacy when its original source is unavailable. No company database was selected for this upgrade.

## HTTP interface additions

All application API calls below require an authenticated session. Send `X-CSRF-Token` from `GET /api/session` with mutations. Lead and report reads use the requesting user's visibility. Writes require ownership or a management role. Numeric placeholders below denote existing record IDs.

| Method and path | Effect |
| --- | --- |
| `GET /api/preferences` | User-facing timezone, delivery mode, intervals, approval, assistant, stage and ranking preferences |
| `GET /api/settings` and `PATCH /api/settings` | Management reads and updates. Submit `settings` and `reason`. Administrator-only fields are checked separately. |
| `POST /api/import/preview` | Multipart `file` with optional `header_row` and JSON `mapping`. Preview outcomes and counts without a commit. |
| `GET /api/import/history` and `GET /api/import/<batch>/rejected.csv` | Manager-wide or uploader-specific batches and rejection download |
| `POST /api/leads/<id>/contact` | Record `contact_at` with a time zone and optional `followup_days` or `followup_at` |
| `GET /api/proposals/<id>/pdf` | Authorized inline PDF or attachment with `?download=1` |
| `POST /api/leads/<id>/messages/<message_id>/associate` | Resolve a held inbound reply with `proposal_id` or `context=general` |
| `POST /api/leads/<id>/reply` | Queue authorized staff text with optional proposal ID and idempotency key `request_key` |
| `POST /api/followups/<id>/approve` | Manager approval of a pending request |
| `POST /api/followups/<id>/reconcile` | Manager disposition of unknown delivery with `outcome` of `delivered` or `not_sent` and a reason |
| `GET /api/automation/health` | Management worker, queue, pause and local integration status |
| `GET /api/reports/records` and `GET /api/reports/export` | Metric, cohort filters, age or month detail, record page or `format=csv` / `format=xlsx` download |

Existing `/api/import` revalidates the original file and mapping. `/api/leads?review=1` returns the classification queue. Lead detail exposes histories. `POST /api/proposals` accepts JSON or multipart JSON `data` and optional `file`, including `revision_of`. Messages, insights, follow-ups, notifications, users and dashboard retain their routes with tighter access checks and expanded responses. `/health` now checks the database version and ledger. Signed provider callbacks continue to use `/webhooks/whatsapp`.

## Guided acceptance run

Use the **isolated demonstration** above. Enter the times in the business timezone shown in the form. Default timezone is Asia/Karachi. Use fictional data throughout.

1. **Establish the starting totals.** Open Overview, note the current lead and confirmed totals, then open Settings. Check local outbox, last worker poll, default intervals 2 and 3, maximum 1, all days and strict ranking. Keep the defaults for the first import.
2. **Import and check ordering.** Choose Spreadsheet import → Import spreadsheet → [the mixed workbook](examples/phase1-mixed-leads.xlsx) → Preview spreadsheet. Confirm 20 valid rows and five per category. Change one column mapping, preview again, then restore the original mapping and commit. Lead count increases from 72 to 92. Compare just these 20 names in the directory against [the answer key](examples/phase1-expected-ranking.csv). Mira Saleem scores 99. Nadia Yamin at 52 precedes Dua Sami at 63 because commercial is in tier 1. Reimport the same workbook. Verify 20 duplicates, no additional leads and a downloadable rejected CSV.
3. **Check review and overrides.** Add a lead named Training Enquiry with `review@example.invalid` as the only contact field. Find it in Classification review, inspect the evidence, select Residential and save. Change the company to Training Textile Mill. The manual category persists until switched back to automatic. In Dua Sami's Edit lead dialog choose Business tier override → Tier 1. Submit once without a reason to see the validation. Enter `Training priority review` and save. Clear it with a reason after comparing the directory, pipeline and report.
4. **Exercise policy.** In Settings change the ranking mode to Opportunity score ranking and compare Nadia and Dua. Choose Authorized manual override ranking and set one lead's priority override to High with a reason. Try a keyword or a score weight and inspect the new explanation. Restore the original values and strict ranking, clearing overrides. Each settings change requires a reason. Inspect Audit log.
5. **Record contact.** On the email-only Training Enquiry select Record first contact, use the current time and the default interval. Verify the event remains and no reminder is queued. On Mira's record opt in using `Fictional training consent` as the source. Record initial contact 15 minutes ago. The general reminder should be due two days from that time. A repeated stage save creates no duplicate.
6. **Record a proposal.** On Mira's Proposals tab choose Record proposal. Enter Industrial rooftop, 300 kW, rooftop modules and inverters, roof survey, PKR 22500000, Email and an actual sending time ten minutes ago. Attach [the sample PDF](examples/phase1-sample-proposal.pdf). Keep the default interval. Open the numbered proposal and use both PDF controls. Verify the general reminder and a separate proposal reminder due three days after dispatch.
7. **Revise and associate.** Record a second, independent proposal titled Carport with its own reminder. Open Industrial rooftop → Record revision. Enter the revised price and a later actual sending time. Verify the original is Superseded, its attachment remains readable, and only its old schedule is cancelled. On Conversation → Log reply enter `Please call about the roof project` and leave the association unspecified. Inspect the notification and held work. Use Associate reply to select the rooftop revision. It becomes Responded and the carport schedule remains eligible. Mark the carport Rejected with a response note and inspect the history.
8. **Review and approve.** Enable management approval in Settings. Log an explicitly general customer reply of `I am interested in a site visit`. This stops its related general reminder. Select English, Urdu and Roman Urdu in turn and use Generate insights. Review the summary, intent, suggested action and draft. Use Review draft reply, edit the wording and queue it in the local outbox. Open Follow-ups → the waiting job → Approve dispatch. After the next worker poll reopen Conversation to inspect local delivery. Test a price objection and an unclear reply for human review.
9. **Check timing and suppression.** Use another open, opted-in fictional lead. Try a preset, a custom future time and No automated follow-up on separate proposals. In Settings choose two reminders with a one-day sequence gap and a working period starting later than the chosen time. Inspect the next permitted due time. Pause, verify that no work is dispatched, and restore the defaults. Log `STOP` on a lead with pending reminders. Inspect consent history and cancelled jobs. Changing the number invalidates the old live reply window. Fresh evidence is required to clear a suppression.
10. **Close and report.** Advance an open opportunity through Contacted, Proposal Sent, Follow-up and Negotiation. Mark it Won with PKR 22000000. Mark another opportunity Lost with reason `Site no longer available`. Verify the change in confirmed value, current wins, losses and conversion in Overview. Select the current closure month, click the sales and aging charts and a team member, then open a record. In Reports switch among lead creation, proposal dispatch and closure, filter by category, stage, priority and representative, and download CSV and XLSX. Reopen the loss with a reason. Inspect the stage and audit histories. In sequential mode an attempted skipped stage is rejected.
11. **Check roles.** In a disposable company workspace use Team to create a sales user and manager with unique test passwords. Assign only one of two test opportunities to sales. In a second browser profile sign in as that representative. Check directory, reports, attachments and conversations. The other opportunity is unavailable. As administrator enable broader read access with a reason and verify that the second opportunity remains read-only. Disable sharing and deactivate the test account. Further authenticated requests from that session fail.
12. **Exercise failures safely.** Run `.\.venv\Scripts\python.exe -m pytest -q tests/test_automation_policy.py tests/test_automation.py tests/test_migrations_reporting.py`. These fixtures simulate rate limits, interrupted dispatch, ambiguous replies, service-window expiry, invalid model output, early receipts, stale heartbeat and failed migration. In a real unknown-delivery case the manager must verify the provider outcome and record supporting evidence before another send is considered. Use the [recovery drill](OPERATIONS.md) on a separate company test directory.

## Validation, credentials and limits

- **Verified locally** — 48 Python cases passed on each of Python 3.11, 3.13 and 3.15. Edge passed 16 scenario groups at both 1376 × 828 and 390 × 844 CSS pixels. See [test evidence](TEST_REPORT.md) for the baseline, release checks and untested boundaries.
- **Credentials** — The demo requires none. Company startup requires an administrator name, email and password. Live WhatsApp needs `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_GRAPH_VERSION`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, approved general and proposal template names and their approved locale. Register the signed callback and confirm account permissions. Optional Ollama requires an installed model and accessible private endpoint. Public service requires a real domain, TLS termination, a protected data directory and managed secrets.
- **External limits** — No real Meta send, inbound account subscription, model inference, public HTTPS, container runtime, load or penetration test was performed. Docker is unavailable here. The integration indicators validate configuration locally. Template approval must be confirmed with Meta. Staff record dispatches and attach PDFs. Uploading a proposal alone does not transmit it.
- **Operational limits** — Single-host SQLite WAL. The worker must run continuously. Pauses and replies cannot recall a request already sent to a provider. Unknown delivery is held for reconciliation. Exactly-once external delivery cannot be guaranteed. The default delivery window permits all days and hours. Set the business schedule before live commissioning. The first 200 preview rows are displayed, with a 5,000-row and 100-column limit and an 8 MiB request limit. PDFs must be static, readable, unencrypted and at most 5 MiB and 500 pages. Document validation does not provide a malware scanning service.
- **Deferred** — Direct Google Sheets and Excel Online sync, accounting, finance, inventory, installation management, customer service and a separately validated PostgreSQL migration. The row intake service and durable customer/proposal identifiers provide starting points for later work.

## File inventory

Compared by file content against the preserved original `SkyWave-Energy-CRM.zip`. Listed paths are relative to the project root. No original source file was removed. Runtime databases, their verified local backups, caches and virtual environments stay outside the source package. The new release artifact is `SkyWave-Energy-CRM-Phase1.zip`.

| Change | Area | Files |
| --- | --- | --- |
| Created | Application | `automation_rules.py`, `contact_actions.py`, `domain_schema.py`, `intake.py`, `migrations.py`, `policy.py`, `proposal_documents.py`, `ranking.py`, `service_logging.py` |
| Created | Guides | `CHANGELOG.md`, `DEPLOYMENT.md`, `IMPLEMENTATION_PLAN.md`, `IMPLEMENTATION_REPORT.md`, `REQUIREMENTS_TRACEABILITY.md`, `TEST_REPORT.md` |
| Created | Setup | `.dockerignore`, `.env.example`, `Dockerfile`, `compose.yaml` |
| Created | examples | `examples/generate_acceptance.py`, `examples/phase1-expected-ranking.csv`, `examples/phase1-mixed-leads.xlsx`, `examples/phase1-sample-proposal.pdf` |
| Created | static | `static/management.js` |
| Created | tests | `tests/test_automation_policy.py`, `tests/test_crm_phase1.py`, `tests/test_migrations_reporting.py` |
| Updated | Application | `accounts.py`, `app.py`, `automation.py`, `conversation.py`, `core.py`, `crm.py`, `demo.py`, `followup_worker.py`, `manage.py`, `reporting.py` |
| Updated | Guides | `ARCHITECTURE.md`, `OPERATIONS.md`, `README.md` |
| Updated | Setup | `requirements.lock`, `requirements.txt` |
| Updated | static | `static/app.css`, `static/app.js`, `static/dashboard.js`, `static/workflows.css`, `static/workflows.js` |
| Updated | templates | `templates/index.html` |
| Updated | tests | `tests/browser_smoke.py`, `tests/browser_steps.js`, `tests/test_automation.py`, `tests/test_crm.py`, `tests/test_workspace.py` |
| Retained | Setup | `.gitignore`, `Start SkyWave Demo.cmd` |
| Retained | examples | `examples/marketing-leads.csv` |
| Retained | static | `static/icons.js`, `static/mark.svg` |
| Retained | tests | `tests/test_management.py` |
