# Phase 1 implementation plan

## Baseline and findings

The review covered the existing Flask application, local schema, CLI, browser assets, fixtures, tests, lockfile and operating guides listed in the brief. The original 16 Python tests passed. The original desktop and mobile Edge harnesses each passed their seven scenario groups. The Windows host has Edge and uv. Docker and npx were unavailable on PATH. The existing demo had 92 leads at inspection, including user additions to the original seed. Preserve them during upgrade.

| Area | Existing behavior and gap | Implementation boundary |
| --- | --- | --- |
| Persistence | Startup creates tables, without tracked upgrades. Operator backup exists. | Snapshot before changing an existing schema, use a versioned transaction with foreign-key and integrity checks, exercise restore from an old database. |
| Access and configuration | Signed sessions, CSRF, role-checked writes, shared account reads. Configuration lives mostly in environment variables. | Centralize owner-scoped reads, privileged settings, validation, transactional recalculation and auditing. Keep provider secrets outside API responses. |
| Intake and sales | CSV/XLSX import, numeric scores, proposals and one active schedule per context already work. Ranking and reporting order differ. | Reuse validation, introduce preview/mapping and intake history, one ranking policy, explainable classifications, stage and consent history, revision-aware PDFs and contact-triggered schedules. |
| Messaging | Signed webhooks, replay protection, safe outbox, claim records and a local assistant exist. Network calls hold the database writer lock. Replies can cancel unrelated proposals. | Fence dispatch in a short transaction, reconcile outside-network outcomes, add contextual response handling, work schedules, approvals, manual replies, health and bounded multilingual assistant output. |
| Reporting | Cohort aggregates use lead-created dates. Confirmed values, response intervals, exports and filtered record drilldowns are absent. | Build all metrics and downloads from one scoped cohort and explicit metric definitions. |
| Interface | Existing mobile shell, directory, kanban, customer record and authenticated fetch wrapper are reusable. | Extend ordinary workflows, management pages, settings, reports, document handling and browser acceptance coverage. |
| Deployment | Windows demo and application CLI are operational. No container manifest. | Preserve Windows startup, add opt-in production setup, persistent local storage, separate worker, health probes, restore drill and reproducible source package. |

## Implementation sequence

1. Establish original Python and browser baselines and capture the existing schema and counts.
2. Add migration coordination, role scope and settings. Preserve the original source archive and test migrations on disposable copies before upgrading the demo.
3. Extend classification, ranking, intake, pipeline and proposal records alongside scheduler, messaging and AI changes. Run focused domain regressions.
4. Wire actual APIs to the existing frontend, reports, exports, review queues and new settings controls. Exercise the main entry points.
5. Verify cross-representative isolation, worker interruption, ambiguous replies, original workflows and migration/restore. Run the full suite and both browser sizes. Verify release contents.
6. Record the file inventory, endpoint and schema changes, demonstrations, metrics, validation evidence and any external verification limits in the requested reports.

All test contacts are fictional. WhatsApp delivery remains simulated. Direct online spreadsheet synchronization, ERP modules and multi-host database migration belong to later phases.
