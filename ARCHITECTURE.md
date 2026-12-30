# SkyWave CRM architecture

The browser, web process and worker use one business database. The operator can run the worker as a separate process or alongside Waitress. SQLite WAL, unique constraints and transactions give staff a single view of leads, proposals and scheduled work. Store the database on local disk on a single host. [SQLite WAL design](https://www.sqlite.org/wal.html)

```mermaid
flowchart LR
    Staff[Sales / management browser] --> Proxy[HTTPS reverse proxy]
    Proxy --> Web[Waitress + Flask]
    Sheet[Excel or CSV] --> Intake[Preview and import]
    Web --> Intake
    Intake --> Domain[CRM and ranking]
    Web --> Domain
    Web --> Reports[Cohorts and exports]
    Web --> Policy[Access and business settings]
    Domain --> DB[(SQLite WAL)]
    Policy --> DB
    Reports --> DB
    Web --> AI[Scoped assistant]
    AI -. optional .-> Ollama[Local model]
    DB <--> Worker[Follow-up worker]
    Worker --> Outbox[Demo outbox]
    Worker --> Meta[Meta Cloud API]
    Meta -->|signed receipts and replies| Proxy
```

## Modules and transaction boundaries

| Source | Responsibility |
| --- | --- |
| `app.py`, `core.py`, `accounts.py`, `policy.py` | App factory, cookie sessions, CSRF, account revocation, owner scope and persisted policy |
| `migrations.py`, `domain_schema.py`, `automation_rules.py` | Verified schema upgrades, foreign keys, indexes, scheduling state and historical backfill |
| `intake.py`, `ranking.py`, `crm.py`, `proposal_documents.py` | Shared intake validation, classification, ranking, stages, versioned proposals and authorized PDFs |
| `automation.py`, `contact_actions.py`, `followup_worker.py` | Webhook authentication, consent, reply association, approvals, durable dispatch and reconciliation |
| `conversation.py` | Bounded per-lead context, deterministic language rules, optional structured model analysis and reviewed response patterns |
| `reporting.py`, `static/`, `templates/` | Authorized reporting snapshots, exports and browser workflows |
| `manage.py`, `demo.py`, `service_logging.py` | Demo isolation, processes, verified backup/restore, logging and health |

A successful mutating API request commits once, including related history, follow-up changes and audit records. A failed request rolls back associated changes. A report uses one read transaction for all panels. Archive bytes live with the proposal in SQLite, so a database snapshot also captures its documents.

```mermaid
erDiagram
    USERS ||--o{ LEADS : owns
    LEADS ||--o{ STAGE_HISTORY : transitions
    LEADS ||--o{ PROPOSALS : receives
    PROPOSALS ||--o| PROPOSALS : revises
    PROPOSALS ||--o| PROPOSAL_FILES : attaches
    PROPOSALS ||--o{ PROPOSAL_HISTORY : records
    LEADS ||--o{ CONSENT_HISTORY : authorizes
    LEADS ||--o{ FOLLOWUPS : schedules
    PROPOSALS o|--o{ FOLLOWUPS : contextualizes
    LEADS ||--o{ MESSAGES : exchanges
    MESSAGES ||--o{ AUTOMATION_HOLDS : triggers
    FOLLOWUPS ||--o{ AUTOMATION_HOLDS : suspends
    IMPORTS ||--o{ IMPORT_REJECTIONS : explains
```

## Intake, classification and ranking

The same normalization and scoring functions power the directory, preview and commit paths. The importer examines prospective header rows, maps recognized columns, supports explicit remapping and checks normalized phone and email against the database and other rows. Commit validates the submitted workbook again. Intake never grants WhatsApp consent. Valid rows and rejected outcomes are recorded together.

Classification compares configurable category keywords in business type, company and requirements, then considers capacity, consumption and estimated project value. Evidence, confidence band and source are visible on the lead. Weak or competing evidence routes a lead to review. Confidence bands express heuristic support. An explicit category survives recalculation until staff clear it.

The original score uses category points (industrial 38, commercial 35, residential 15, small business 14), plus capacity, value, consumption and requirement evidence. Configurable multipliers apply to those five components. The score is capped at 100. Default High begins at 60 and Medium at 35. Strict ranking places industrial and commercial in tier 1, residential in tier 2 and small business in tier 3. Within a tier, the shared ordering uses score, estimated value, capacity, consumption and record ID. Opportunity mode leads with score. Manual mode honors explicit priority ordering. An authorized tier override can change a lead's normal business tier. Settings and overrides are audited.

## Pipeline, proposals and consent

Stage history records actor and actual event time when available. Contact recording anchors the general reminder. Recording a proposal anchors its own reminder. A customer can have several proposal contexts. Superseding a version cancels reminders for that version. Closing a deal stops its automation. Historical records lacking an actual closure time or confirmed sale value retain unknown values after migration.

A version has a unique number, sending channel/employee, dispatch time, PKR amount and optional validated PDF. Files are read through an authorized lead/proposal join. Manual communication, inbound webhook messages, consent changes, notes and stage transitions provide distinct evidence. When association is ambiguous, staff can resolve the reply from the lead's conversation.

## Dispatch and recovery

```mermaid
stateDiagram-v2
    [*] --> Pending
    Pending --> Pending: paused / approval / hours / review
    Pending --> Cancelled: reply or loss of eligibility
    Pending --> Processing: committed dispatch decision
    Processing --> Completed: simulated or accepted
    Processing --> Pending: bounded explicit rate rejection
    Processing --> Failed: definite rejection
    Processing --> Unknown: ambiguous result or abandoned claim
    Unknown --> Completed: verified delivered
    Unknown --> Failed: verified not sent
```

The worker takes a short SQLite write transaction to check policy, consent, phone, lead/proposal state, due time, prior replies, existing claims, working hours and reminder budget. It records the dispatch decision, releases the writer lock, and performs the bounded network call. A second transaction records the outcome. A customer reply or pause that commits after dispatch begins cannot recall an in-flight provider request. Uncertain outcomes require human reconciliation. Accepted, delivered and read are separate provider states. There is no exactly-once external-delivery guarantee.

The CRM restricts free-form live replies to an authorized operator and an eligible customer-service window. Automated WhatsApp reminders use an approved template with a bounded first-name parameter. Suggested wording is available for staff review. The assistant has no write or send tools. [Meta service messaging](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages/)

## Access and reporting

Administrators and managers have company-wide visibility. Representatives see assigned leads by default. An administrator can explicitly grant broader read visibility. Editing other owners' leads, changing ranking policy, managing users, approving work and viewing management configuration have separate authorization checks. The same owner predicate protects details, subordinate records, AI, notifications, reports and downloads. Password hashes, CSRF, versioned sessions, HTTP-only cookies, signature verification and content security headers remain in force.

Dates in storage are UTC. User-entered business days use the configured IANA timezone, initially Asia/Karachi. Date filters select a lead cohort using creation, proposal dispatch or actual closure. With proposal date basis, proposal counts include only versions dispatched within the selected period. Other linked metrics describe the chosen leads. Each dashboard response includes its timestamp and metric definitions. Conversion is current won opportunities divided by all selected opportunities. Confirmed value sums known actual won amounts. Response time measures the first logged inbound message after recorded initial contact. Monthly sales group current wins with known closure dates by business-local month.

Future Google Sheets and Excel Online connectors can supply rows to the intake service. Finance, accounting, inventory, installation and service modules can reference the existing lead and proposal identities. Multi-host writes would require a separately tested database and worker migration. No PostgreSQL migration ships in Phase 1.

