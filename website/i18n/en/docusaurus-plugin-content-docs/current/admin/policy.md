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
