---
title: Policy
---

# Policy

Set the level of personal data protection and conversation policies, and review the audit log.

## Policy settings

| Item | Description |
|---|---|
| Personal data masking | Always masks national ID numbers, card numbers, phone numbers and email addresses in requests to a model that may send data outside, and stores them masked. The original can't be sent. Requests processed only by internal models never leave, so they aren't masked and are stored as written |
| Personal data protection for external models | In Chat, asks the user how to proceed when personal data is detected and the model may send it outside. Reports and slides don't ask: they are processed by an internal model, or the personal data is masked before sending if the chosen model isn't available internally |
| Internal models for personal data | A priority list of internal models for requests with personal data or internal material. Reorder it with the arrow buttons or by dragging. If the model chosen for a request with internal material isn't available internally, the first model in the list is used. On the privacy dialog, "Switch to an internal model" shows only the selected models, with the first one preselected. **If you leave it empty**, users can only choose masking or editing |
| Process internal material with internal models only | Requests with attachments, project files or memory, and chats with an agent that has sources, are processed only by internal models, and that conversation doesn't use external models from then on. If an external model was selected, one of the internal models for personal data is used instead. If none is available, the request isn't sent |
| Web search in internal-only conversations | How web search works in internal-only conversations. "Ask every time" (default) shows the search terms and asks before sending; "Always allow (search terms only)" sends them without asking; "Disabled" blocks web search. The content of files is never sent |
| Allow sending originals externally | Whether users can send the original text after seeing the warning. Not possible while personal data masking is on |
| Blocked words | Refuses requests that contain one of the words without using credits and records them in the audit log |
| Idle sign-out | In minutes. 0 turns it off |
| Conversation retention | In days. Conversation text, earlier answers and processing steps past the retention period are deleted automatically every hour. This also applies to existing conversations. Shortening the period asks for confirmation, then deletes at once and shows the number deleted. Records and usage are kept |
| Audit log retention | From 1 to 10 years. The default is "Keep forever". Entries past the period are deleted automatically every hour, and also disappear from users' own access logs and from the record of earlier agreements. Shortening the period asks for confirmation, then deletes at once |

If the policy can't be loaded, sending is blocked in Chat, reports and slides for safety (503).

**Personal data protection for external models** applies to **May switch to external** models as well as external ones, because they may switch to an external model during busy times.

## Audit log

The audit log records the time, account, action, target and access location. It covers sign-ins, failures, approvals, suspensions, permission changes, setting changes, key issuance and revocation, password resets, token reuse detection and more. Search by account, action or IP address. Select the Time, Action, Target or Access location heading to sort. **Export CSV** downloads all pages with the current filters and sort order (up to 50,000 rows), and the export itself is recorded in the audit log. You can't edit or delete individual entries. If **Audit log retention** is set, only entries past the period are deleted.

### Tamper check

Each audit log entry is sealed with a secret key held by the server, and the database refuses changes to and deletion of sealed entries. Once a day every entry is checked for changes, deletions and insertions, and the result appears above the audit log. Select **Check now** to check at any time.

The check can't find a database rolled back to an earlier point as a whole, or an entry changed before it was sealed (usually 30 seconds; up to 6 hours for personal data entries). Compare the log with the copies in the log files or on the log server. The server administrator sets up the log server.

### Security alerts

When something looks suspicious, the account menu shows it and the details appear above the audit log. If [mail](system.md) is set up, every administrator also gets an email. Select **Mark as reviewed** to clear an alert.

| Alert | When |
|---|---|
| Account locked after repeated failed sign-ins | An account was locked after failed sign-ins in a row |
| Failed sign-ins to many accounts from one IP address | 20 or more accounts failed to sign in from one address within 10 minutes |
| Used sign-in token presented again | The sign-in may have been stolen. That sign-in is ended automatically |
| Administrator role granted | A user was made an administrator |
| Audit log may have been tampered with | The tamper check found a problem |
| Audit log protection started over | Expected right after an update or a change of the signing key. Otherwise, the seals may have been deleted |
| Logs can't be saved or sent | Log files couldn't be written or the log server couldn't be reached for 5 minutes or more |
