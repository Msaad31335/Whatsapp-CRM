# Phase 1 test report

**14 December 2026 · Windows · SkyWave Energy CRM**

## Execution summary

| Check | Result | Scope |
| --- | --- | --- |
| Original Python baseline | 16 passed | Existing suite before edits |
| Original desktop and mobile browser baseline | 7 groups passed on each | Existing Edge browser harness before edits |
| Release Python 3.15.2 | 48 passed, 0 skipped | Project virtual environment |
| Release Python 3.11 | 48 passed, 0 skipped | Fresh uv environment using the release lock |
| Release Python 3.13 | 48 passed, 0 skipped | Fresh uv environment using the release lock on Windows |
| Release desktop Edge | 16 groups passed | Measured 1376 × 828 CSS px |
| Release mobile Edge | 16 groups passed | Measured 390 × 844 CSS px |
| Source checks | Passed | Ruff Pyflakes rules, no undefined or unused symbols reported |
| Data migration and restore | Passed | Legacy fixtures, interrupted upgrade, snapshot, restore, foreign keys, version and ledger checks, existing demo rehearsal and actual upgrade |
| Loopback operation | Passed | Waitress on 127.0.0.1 port 8787, health, CSRF-protected demo entry, settings, dashboard, report count, worker heartbeat and local outbox |
| Example data | Passed | 20 shuffled rows, five per category, blank category inputs, exact ranking key and all 20 duplicates on repeat. Sample PDF parsed, extracted and visually checked. |
| Container files | Static checks passed | Compose schema, volume and probes, base manifest lookup. Runtime commissioning remains open. |

The counts above describe the same Python cases repeated across interpreters. Browser counts refer to workflow groups with multiple assertions each. Focused regressions were run during implementation, including automation, migration/reporting, CRM, management and browser checks. Original tests use the versioned schema bootstrap. Assertions now require a reason for an override, an actual confirmed win amount and denial of unrelated records. The original browser flow also verifies failure without a reason and that preview leaves the directory unchanged.

## Reproduce

Run from the extracted source root after installing the dependencies in [README](README.md).

```powershell
.\.venv\Scripts\python.exe -m pytest -q --tb=short -r s -p no:cacheprovider
.\.venv\Scripts\python.exe tests\browser_smoke.py
.\.venv\Scripts\python.exe tests\browser_smoke.py --mobile
uv run --isolated --no-project --python 3.11 --with-requirements requirements.lock python -m pytest -q --tb=short -r s -p no:cacheprovider
uv run --isolated --no-project --python 3.13 --with-requirements requirements.lock python -m pytest -q --tb=short -r s -p no:cacheprovider
uvx ruff check --no-cache --select F .
```

The two additional interpreter runs and Ruff use uv. The browser harness locates Edge, Chrome or Chromium or accepts `BROWSER_PATH`. It launches a disposable profile against a temporary Flask database, forces the outbox and disables the model. The phone viewport is a same-origin frame on the temporary test server because Windows Edge limits the top-level window's minimum width. Only the test server permits this frame. Production frame protections are unchanged. The phone run exercises CSS responsiveness in Edge. It does not measure native iOS or Android behavior.

## Python coverage

| Test module | Main assertions |
| --- | --- |
| `test_crm.py` | CSV errors and normalization, XLSX recalculation, atomic proposal rollback, ownership and overrides |
| `test_crm_phase1.py` | Expected workbook order, preview, mapping, rejection isolation, ranking modes, low-confidence review, pinning, closure, custom and disabled schedules, archived revisions, valid/invalid PDF and authorization, changed phone and stale consent |
| `test_automation.py` | Concurrent claims, signed callbacks, duplicate opt-out, notifications, response cancellation, rate limits, interruption and monotonic receipts |
| `test_automation_policy.py` | Actual contact, overdue handling, weekends, pause and approval, sequence budget, multiple proposals, ambiguous association, concurrent writer during send, early receipts, unknown reconciliation, verified manual window, multilingual opt-outs, unsafe model fallback, staff isolation |
| `test_workspace.py` | Staff revocation, filtered dashboard cohort and simulated Ollama and Meta request/response contracts |
| `test_management.py` | Demo persistence, unmarked database rejection, first administrator and verified backup |
| `test_migrations_reporting.py` | Original IDs, snapshot and restore, rollback, policy persistence, secret redaction, business-local date boundaries, conversion and PKR, response duration, exports, schema disagreement, worker probe and CLI recovery |

## Browser workflows

Both screen sizes passed the following groups.

1. Staff sign-in and management overview.
2. Lead creation, consent, classification, opportunity score and record navigation.
3. Recording a proposal with a two-day reminder.
4. Proposal response and cancellation while a separate general reminder is supported.
5. Customer reply, cancellation and assistant.
6. Activity note, override reason, CSV preview and commit counts, directory search.
7. Import history and rejected CSV contents.
8. Settings, delivery health and approval policy.
9. Proposal filters, Excel export and customer drill-down.
10. Revision, superseded history and authenticated PDF download.
11. Manager approval of a proposal reminder.
12. Assistant language selection, editable reply, outbox queue and opt-out cancellation.
13. Review queue, manual classification, first contact and consent restriction.
14. Lost reason and audited reopening.
15. Dashboard age and monthly sales drill-down filters.
16. Pipeline, proposals, follow-ups, notifications, team, audit log and sign-out.

## Data and recovery evidence

The pre-upgrade copy and the upgraded demo passed SQLite quick and foreign-key checks. Compared all existing table keys plus selected identity, assignment, relationship, pricing and message columns before and after migration. The migration rehearsal preserved 5 users, 92 leads, 57 proposals, 29 follow-ups, 46 messages, 218 activities and 8 notifications. The live local startup preserved these records and processed seven overdue items into the **local outbox**. At the verification point there were 53 messages and 225 activities. Classification evidence generated additional audit records. A subsequent loopback read returned 92 leads, 57 proposals and a healthy worker.

A simulated exception during the upgrade rolled back the transaction. Tests verified the pre-change snapshot, repeat startup, a missing ledger, a newer schema, backup verification, restore into a new directory, refusal to overwrite an existing restore and the worker's nonzero exit for stale or absent heartbeat. The example workbook and matching PDF contain fictional information. No company snapshot is shipped.

## Release and boundaries

The release check compares the compressed archive to the selected project files, tests CRCs, checks local documentation links and runs the Python suite in an extracted checkout. Its source allowlist excludes `instance`, `.env`, all database snapshots, local virtual environments, caches and other ZIPs.

- Docker, Compose and Podman executables were unavailable on this host. No image build, volume mount or container runtime health check was executed. Python 3.13 testing on Windows does not validate the Linux container.
- The provider tests intercept transport or use a local sender. They exercise payload shape, signed synthetic events, failure paths and queue transitions. No Meta account, approved live template, webhook subscription or physical test recipient was used.
- Optional Ollama was checked with deterministic responses, invalid responses and simulated unavailability. No installed model was exercised, and natural-language accuracy was not benchmarked. The demo uses the rule-based assistant.
- Public DNS, TLS, reverse proxy, long-duration operation, load testing, disaster-recovery objectives and independent security review are outside these checks. See [Deployment](DEPLOYMENT.md) and [Operations](OPERATIONS.md) before live use.
