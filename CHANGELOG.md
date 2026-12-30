# SkyWave Energy CRM changelog

## Phase 1 · 14 December 2026 · SQLite schema 1

### Sales workflows

- Added classification evidence and review, configurable keyword and numeric rules, four business categories and a common ordering for directory, pipeline, dashboard and priority reports. Preserved the numerical opportunity score and its explanation.
- Added mapped CSV and Excel preview, duplicate and row error reporting, transactional import, batch history and rejected CSV downloads. The importer grants no WhatsApp consent.
- Added initial contact, response and outbound timestamps, next activity, age, stage history, stage policy, loss reason, confirmed won amount and audited reopen.
- Added numbered, revision-linked proposals, sending details, static PDF validation, protected document retrieval, response history and context-specific cancellation.

### Communication and management

- Added separate general and proposal reminders with configurable defaults, custom dates, suppression, business-local hours, sequence limits, approvals and emergency pause.
- Added consent history, multilingual opt-out, customer reply association, review holds, authorized replies, approved-template configuration, receipt handling and manager reconciliation.
- Added scoped English, Urdu and Roman Urdu assistance. Optional model output is limited to validated classifications. Local rules and reviewed wording support offline use.
- Expanded management reporting with confirmed sales, date bases, response time, aging, performance, drill-downs, pagination and CSV/XLSX exports.

### Reliability and rollout

- Restricted sales access to assigned records by default. Administrator-enabled shared reads preserve owner-only edits. Policy changes and overrides require audit reasons.
- Added a migration ledger, verified pre-change backups, rollback checks, recovery commands, queue monitoring, structured logs and a shorter worker transaction around each provider request.
- Added a locked Windows setup, single-host Docker and Compose configuration, operator documentation, business acceptance files, additional Python regressions and expanded Edge scenarios.

### Upgrade notes

Stop older processes before sharing the upgraded database. Version 1 takes a snapshot and preserves original keys. Historical sales with unknown confirmed amounts or dates remain incomplete until supported by business records. The first worker poll can process overdue eligible jobs. Review existing queues with messaging paused before commissioning a live workspace. See [Deployment](DEPLOYMENT.md), [Operations](OPERATIONS.md) and [Test evidence](TEST_REPORT.md).
