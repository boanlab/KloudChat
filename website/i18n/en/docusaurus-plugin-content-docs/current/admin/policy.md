---
title: Policy and routing
---

# Policy and routing

Set the level of personal data protection, audit logging and automatic model selection (Super Agent).

## Policy settings

| Item | Description |
|---|---|
| Personal data masking | Always masks national ID numbers, card numbers, phone numbers and email addresses in requests to a model that may send data outside, and stores them masked. The original can't be sent. Requests processed only by internal models never leave, so they aren't masked and are stored as written |
| Personal data protection for external models | In Chat, asks the user how to proceed when personal data is detected and the model may send it outside. Reports, slides and shared chatbots don't ask: they are processed by an internal model, or the personal data is masked before sending if the chosen model isn't available internally |
| Internal models for personal data | A priority list of internal models for requests with personal data or internal material. Reorder it with the arrow buttons or by dragging. If the model chosen for a request with internal material isn't available internally, the first model in the list is used. On the privacy dialog, "Switch to an internal model" shows only the selected models, with the first one preselected. **If you leave it empty**, users can only choose masking or editing |
| Process internal material with internal models only | Requests with attachments, project files or memory are processed only by internal models, and that conversation doesn't use external models from then on. If an external model was selected, one of the internal models for personal data is used instead. If none is available, the request isn't sent |
| Web search in internal-only conversations | How web search works in internal-only conversations. "Ask every time" (default) shows the search terms and asks before sending; "Always allow (search terms only)" sends them without asking; "Disabled" blocks web search. The content of files is never sent |
| Allow sending originals externally | Whether users can send the original text after seeing the warning. Not possible while personal data masking is on |
| Blocked words | Refuses requests that contain one of the words without using credits and records them in the audit log |
| Idle sign-out | In minutes. 0 turns it off |
| Conversation retention | In days. Conversation text, earlier answers and processing steps past the retention period are deleted automatically every hour. This also applies to existing conversations, Shortening the period asks for confirmation, then deletes at once and shows the number deleted. Records and usage are kept |

If the policy can't be loaded, sending is blocked in Chat, reports and slides for safety (503).

**Personal data protection for external models** applies to **May switch to external** models as well as external ones, because they may switch to an external model during busy times.

## Audit log

The audit log records the time, account, action, target and access location. It covers sign-ins, failures, approvals, suspensions, permission changes, setting changes, key issuance and revocation, password resets, token reuse detection and more. Search by account, action or IP address. Select the Time, Action, Target or Access location heading to sort. **Export CSV** downloads all pages with the current filters and sort order (up to 50,000 rows), and the export itself is recorded in the audit log. You can't edit or delete the log from the screen.

## Super Agent

**Super Agent** and **Super Agent (internal only)** are at the top of the model picker. For each question, a model is selected from the table below, within the user's allowed models.

- **Classifier model**: classifies questions whose type the rules can't determine. Only free internal models can be selected.
- **Table by task type**: sets the Super Agent model, the Super Agent (internal only) model and the reasoning effort for each task type. Retries and questions that got an empty answer go to the model set for "After a retry or an empty answer". **Reset table to defaults** restores the default table, which is based on evaluations.
- **"Dashboards and charts"**: handles requests for code and artifacts that draw dashboards, charts or graphs ("make a dashboard from this monthly sales table"). Other code and artifacts (calculators, store pages, games, Python code) are written by the model set for "Code". It doesn't apply to questions that don't ask for anything to be built, such as what a chart means.
- **"Internal material"**: handles questions about attachments, project knowledge or an agent's files (except simple questions, reports and retries). When set to **Use the task type's model**, the model set for the original task type is used. This is the default for both columns. If the model in the internal-only column doesn't respond, the internal-only default (Qwen3.8 Flash) takes over and continues the answer. The model that failed is left out for a while (1 minute after high demand, 5 minutes after other errors).
- **"Document outline and structure", "Difficult parts of a document" and "Document revisions"**: while a report or slides are being written, these handle the outline (the storyline for slides), the difficult sections, and revisions to parts that failed a check. The model set for "Reports and slides" writes the rest. If you leave one empty, the "Reports and slides" model handles that stage too.
- **"Complex documents"**: handles documents that follow a form (PowerPoint, Word, HWPX), documents that must cover many files (a request about each file, or six or more source files), slides with a chart from data or a paper's figures, and documents with a very long source. The default for both columns is the internal model Qwen3.8 Flash at high reasoning effort. Ordinary documents are written under "Reports and slides" by the same model without reasoning. If you leave a column empty, this row doesn't apply to that column. "Fast" turns reasoning off without changing the model, and "Deep" raises the reasoning effort to the maximum. Revision requests stay with the model that wrote the first version. If you set a model other than the "Reports and slides" one and it doesn't respond or takes too long, the "Reports and slides" model continues the document. If you set a slow internal model, you can use the environment variable `COMPLEX_DOCUMENT_SLOTS` (0 by default, no limit) to limit how many run at the same time across all API servers. Requests over the limit show "Waiting · #n in line" and, after `COMPLEX_DOCUMENT_WAIT_SEC` (120 seconds by default), are written by the "Reports and slides" model.

New conversations start with the default model for each screen, set under **System › Models**. The default for chat, reports, sheets and slides is Super Agent. If the user has selected a model on the home screen or under **Settings → Preferences**, that model takes priority.
