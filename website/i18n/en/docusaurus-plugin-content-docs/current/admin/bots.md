---
title: Approving shared chatbots
---

# Approving shared chatbots

When a member shares an agent as a chatbot, other members can use it right away. Opening it to people who aren't signed in, with **Anyone with the link** or **Anyone**, requires an administrator's approval. Handle these requests under **Manage shared chatbots** in the account menu. The menu shows a count when requests are pending.

## What to review

Open a request to see the version that will answer once it's approved:

- Instructions, the department and contact details, the greeting, the tools and checks it uses, and the answer model (an internal model)
- The list of sources and the number of values in them that look like personal data
- The owner, the daily credit limit, and the history so far (requests, decisions, new versions)

**Approve** opens the requested scope together with that version. **Reject** requires a reason, which the owner sees on their management page. A rejected chatbot keeps answering within its previous scope.

When a chatbot open to people who aren't signed in gets a new version, you review it the same way. Until you approve it, the last approved version answers.

## Channel requests

The owner of a chatbot shared with "Anyone with the link" or "Anyone" can request the **Embed on other sites**, **API** and **MCP** channels. The request appears in the same approval queue as "Channel request", and the review screen shows the requested channels and the sites it will be embedded on.

- **Approve** opens the requested channels. An embedded chat appears only on the sites you approved. Adding a site requires approval again.
- **Turn off public access** also closes the embed, API and MCP channels. Requests from the embedded chat, the API and MCP are then refused immediately.
- The channels that are open now are listed under **Open channels** on the right of the review screen.

## Reading conversations

Use **Conversation access** on the review screen only to look into abuse reports. You must enter a reason before the conversation list and contents open, and personal data is masked. The date and reason are recorded in the audit log and on the owner's management page (**Administrator access log**). Conversations made with an API or MCP key are labeled "API or MCP key".

## Closing and pausing

| Action | Result |
|---|---|
| Turn off public access / Turn off link sharing | Limits sharing to your organization. Visitors who aren't signed in can't open the chatbot from their next request |
| Pause / Reopen | Stops or resumes answering questions from all visitors |
| Close chatbot | No one but the owner can open it |

Every action requires a reason and is recorded in the audit log. Reading a shared chatbot's conversations to look into abuse also requires a reason and is recorded.

## Operating notes

- Visitors who aren't signed in are identified by a browser cookie. Per-minute and daily request limits for each address, plus a daily limit on new visitors and conversations, help prevent abuse. The address comes from the `X-Forwarded-For` header sent by the proxy in front, so set `KCHAT_TRUSTED_PROXIES` on the web container to the actual proxy address only.
- Shared chatbots can process a limited number of answers at the same time (16 by default). Questions over the limit wait briefly. If they still can't be processed, the visitor sees a message that the chatbot is busy. Change the limit with **Concurrent shared chatbot answers** (1 to 1000) under **System settings › Policy**.
