# Operating SkyWave CRM

## Daily controls

| Action | Operator path |
| --- | --- |
| Review global messaging state | Settings → automation and integration status. The outbox records simulated sends. The live configuration indicator checks local settings. |
| Pause or resume outbound work | Change global automation in Settings and record a reason. Dispatch checks current policy. Already-started provider requests can still complete. |
| Change staff access | An administrator uses Team. Deactivating an account or updating its access invalidates the existing session. Sales ownership applies by default. |
| Inspect overdue work | Reports → overdue follow-ups. Settings shows queue age, pending approvals, review holds and the worker heartbeat. Check working hours, consent and association before rescheduling. |
| Review a failed or unknown outcome | Open Follow-ups and the customer's history. A manager reconciles an uncertain delivery with the verified outcome and evidence. |
| Correct intake | Review spreadsheet mapping and classifications before commit. Download the rejected rows from import history. Fix the source data before uploading again. |
| Inspect or correct a classification | Open Classification review, inspect matched rules, then save an explicit category or improve the administrator's rules. |
| Investigate a change | Managers can open Audit log. The customer record also contains stage, contact, proposal, consent and message histories. |

Default initial-contact follow-up is two days after actual contact. Default proposal follow-up is three days after actual dispatch. A custom future date, a different interval, or no automation can be selected. Eligible general and proposal contexts can coexist. Default policy permits one reminder, all weekdays and a full-day delivery window. Configure the organization's actual working schedule, business timezone and approved templates before live use. Additional sequence intervals are day gaps following the preceding completed reminder. Review the effect of a policy change in the existing queue. The dispatcher rechecks the active policy before sending.

Interval changes apply to new schedules. Existing due times are retained unless a dispatch must move to the next open working period. Pausing preserves queued work and prevents new automated schedules. Resuming makes overdue work eligible again. Lowering the reminder limit stops further dispatches over the limit. The worker applies an enabled approval gate to unapproved pending work. Turning the gate off leaves existing approval requests on hold until a manager explicitly approves or cancels them. A template reminder uses the current configured name at dispatch. A queued manual reply retains the exact reviewed text. Changes to scoring or classification rules recalculate derived values in the same transaction, preserving manual selections.

Record consent with the customer, destination, source and timestamp. The spreadsheet importer does not grant opt-in. A recognized opt-out revokes permission and stops pending outreach. Changing a destination invalidates old identity associations. A new number requires its own consent. A staff-entered reply can document a conversation. Only a verified provider message opens the free-form **live** reply window in this implementation.

## Configure WhatsApp

Provision the company's Meta WhatsApp Business Account, sending number, application and authorized token. Set the following in the actual web/worker service environments. Keep secret values in the deployment secret store. The application exposes configuration state without returning token values.

| Variable | Purpose |
| --- | --- |
| `WHATSAPP_MODE` | `outbox` by default. Set `live` only during authorized commissioning. |
| `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_GRAPH_VERSION` | Business sending-number ID and a Graph version supported for that app |
| `WHATSAPP_ACCESS_TOKEN` | Provider credential authorized for the sending number |
| `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` | Verify raw POST signatures and the setup GET challenge |
| `WHATSAPP_TEMPLATE_GENERAL`, `WHATSAPP_TEMPLATE_PROPOSAL` | Defaults for approved template names; management can select names in Settings |
| `WHATSAPP_TEMPLATE_LANGUAGE` | Approved template locale, initially en_US |

Create general and proposal templates with **one positional body text parameter** for the first name. Match the template name and language exactly. Register the HTTPS callback at `https://your-crm-host/webhooks/whatsapp`, subscribe the app to the business account and enable the messages field. Preserve the raw body and the `X-Hub-Signature-256` header. The callback checks the configured number ID. Known customers are matched by phone or previously bound provider identity. [Meta Cloud API onboarding](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started) · [Meta template documentation](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview)

Use a designated consenting company test recipient to validate both templates, a reply, the 24-hour window and status receipts. Compare the CRM provider ID and outcome with Meta's own record. Restore the local-outbox setting after a commissioning exercise if live operation has not been authorized. A scheduled job retains its channel. [Meta service-message rules](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages/)

**Outcomes.** Local means saved in the outbox. Accepted means Meta returned a message ID. Sent, delivered and read are separate receipt states. Failed is a recorded negative outcome. Unknown means the external outcome needs human confirmation. Explicit rate-limit rejections have bounded retries. A timeout, interrupted dispatch or uncertain gateway response does not trigger automatic resending. A customer reply arriving during an external request may still follow a successful send. Resolve an ambiguous proposal association in the conversation before releasing its held contexts.

## Optional assistant

Set `OLLAMA_MODEL` to a locally installed model tag. `OLLAMA_BASE_URL` defaults to `http://127.0.0.1:11434`. For containers, select a private service address reachable from the web container. Restart the web process after changing the environment and enable the assistant in Settings. Use an endpoint authorized to handle CRM information, since customer-supplied text can contain personal data. [Ollama chat API](https://docs.ollama.com/api/chat)

The assistant receives one authorized lead's bounded history, requirements, proposals and follow-up outcomes. It detects interest and objections and recommends a human response when needed. Model output is validated. Staff can review a personalized draft in English, Urdu or Roman Urdu. Scheduling, consent, dispatch and proposal terms remain under application policy and authorized staff control. If a model is missing or unavailable, deterministic rules supply the available analysis.

## Back up and restore

Use the same company data directory as the server. The database includes messages, staff password hashes, private PDF data and a locally generated session key unless an external key is configured. Protect backups accordingly. Store deployment secrets separately.

```powershell
$env:SKYWAVE_DATA_DIR = 'C:\ProgramData\SkyWave\crm'
.\.venv\Scripts\python.exe manage.py backup --output 'D:\SkyWaveBackups\company-snapshot.sqlite3'
.\.venv\Scripts\python.exe manage.py verify-backup --input 'D:\SkyWaveBackups\company-snapshot.sqlite3'
.\.venv\Scripts\python.exe manage.py restore --input 'D:\SkyWaveBackups\company-snapshot.sqlite3' --directory 'D:\SkyWaveRestore\drill-01'
```

Choose a new filename for each backup and an empty directory for restore. The backup uses SQLite's snapshot API, can run while the CRM is active, and refuses to overwrite an existing backup. The restore command verifies source and destination. For a drill, start the restored copy without a worker in a separate shell:

```powershell
$env:SKYWAVE_DATA_DIR = 'D:\SkyWaveRestore\drill-01'
$env:SKYWAVE_HTTPS = '0'
$env:WHATSAPP_MODE = 'outbox'
.\.venv\Scripts\python.exe manage.py serve --port 8010 --no-worker
```

Inspect records in a separate browser profile. Before a real cutover, stop the prior processes, preserve the previous data directory, and reconcile any sends or incoming replies after the backup's capture time. A previously pending job might have reached its customer. Correct its state before restarting the worker. Start web and worker against the same validated local directory.

## Troubleshooting and limits

Run `manage.py worker-health` and examine JSON logs for overdue work, a missing heartbeat, provider failures or migration failures. A worker must be running continuously to dispatch due work. A host outage can delay delivery until the next eligible poll. Keep backups on separate protected storage and exercise restores to match the business recovery objective. Consult [Deployment](DEPLOYMENT.md) for service setup and [Test report](TEST_REPORT.md) for the boundaries of the release checks.

