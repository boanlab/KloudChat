---
title: Privacy
---

# Privacy

This page explains where your input and attachments are stored, where they're sent, and what happens when personal data is detected.

## Where data is stored and sent

| Data | Storage location | Sent outside | When it's deleted | Administrator access |
|---|---|---|---|---|
| Conversations and answers | Your organization's server | Depends on the model. Requests to **External provider** models are sent to the external service. **May switch to external** models send data only when they switch to an external model. **Internal only** models never do. | When you delete them, or when the retention period set by the administrator has passed | There's no screen for viewing them. Exceptions: a copy of a conversation you attach to [Feedback and issues](personal/issues), and conversations with a shared chatbot opened to look into abuse (recorded with the reason in the audit log). |
| Attachments and project knowledge | Your organization's server | Same as conversations. | When the file, the conversation, or the project is deleted | Can see only how much storage they use. |
| Memory | Your organization's server | Sent to the model together with the request. | When you delete it | Can't view. |
| Web search terms | Your organization's server (saved with the conversation's processing steps) | Sent to the search engine when search mode is Always or Auto. | When the conversation is deleted | Same as conversations. |
| Image and audio prompts | Your organization's server | Depends on the selected model. In most cases, they're sent to an external service. | When the artifact is deleted | Can't view. |
| Usage and sign-in history | Your organization's server | Not sent. | Follows the policy set by the administrator. | Can view. This includes tokens, credits, sign-ins, and records of policies applied. For detected personal data, only the type and count are recorded, not the values. |

To see where a model processes data, check its **Internal only**, **May switch to external** or **External provider** label in the model list. [Choosing a model](chat/models)

## Personal data detection

KloudChat detects phone numbers, national ID numbers, payment card numbers, IP addresses, private keys, API keys and JWT tokens, and email addresses. Names and addresses aren't detected.

### Chat

If the administrator has turned on **Personal data protection for external models** and the selected model may send data outside, the **"This request contains personal data"** dialog appears before the request is sent. It shows the types and number of items detected, but not the values themselves.

| Option | Description |
|---|---|
| Switch to an internal model | Processes this request with an internal model set by the administrator. |
| Mask personal data and use the selected model | Replaces the personal data with placeholders before sending. |
| Send as is to the external model | Sends the original text without masking. Shown only if the administrator allows it. |
| Back to editing | Returns to the composer without sending. |

If you don't want to choose every time, set the default under Settings → Preferences → **Requests with personal data** → **Default action**.

### Reports, slides, images and the API {#reports-slide-decks-images-and-the-api}

If the administrator has turned on **Personal data protection for external models**, reports and slides are processed without a dialog. If an internal model is writing the document, it continues without switching to an external one. If it's an external model, detected personal data is masked before sending. For image generation and API calls, detected personal data is masked and sent without asking.

### Shared chatbots

When **Personal data protection for external models** is on, the chatbot's internal model answers questions that contain personal data, without a dialog, and never switches to an external model, even during busy times. If personal data masking is on and the chatbot's model may switch to an external one, the personal data is masked first.

### When personal data masking is on {#when-always-on-masking-is-set}

Personal data is masked in requests to a model that may send data outside, and **the conversation history is also stored in masked form**. Requests processed only by internal models aren't masked and are stored as written. When you open it again later, you see only placeholders, and you can't send the original text. "The conversation is saved with this content masked." appears below the answer.

## Process internal material with internal models only

When the administrator turns on this policy (on by default), requests with attachments, project files or memory are processed only by internal models. From then on, that conversation doesn't use external models.

- If you selected an internal model, it answers and never switches to an external one, even during busy times.
- If you selected an external model, one of the administrator's **Internal models for personal data** answers instead.
- If no internal model is available, the request isn't sent.

The same applies when you create images, charts, diagrams and audio. In project conversations, conversations with attachments and internal-only conversations, they're made only by internal models, whichever model you selected. If you selected an external image model, the **Internal image model** in Settings → Preferences is used instead. If no internal model is available, they can't be made.

The same applies to document edits (rewriting a section, slide or block, and reviews). Documents made in these conversations, and documents containing personal data, are edited only by internal models. The personal data isn't masked in this case, because masking would leave placeholders in the document. If no internal model is available, the edit can't be made. Web fact-checking isn't available for these documents, because the text would be sent to external search engines.

## Internal models and internal-only conversations

Internal models run on your organization's own servers. Those labeled **May switch to external** may switch to an external model during busy times; those labeled **Internal only** never do.

Turn on **Internal-only conversation** in the model picker, and no model in that conversation switches to an external one. In an internal-only conversation:

- Page reading and MCP servers aren't available.
- Web search asks you each time, sends only the search terms, or is turned off, depending on the administrator's policy (**Web search in internal-only conversations**). The content of your files is never sent.

## Share links

Depending on the scope you set, a shared conversation can be viewed by all signed-in users or by anyone with the link. [Sharing](write/share)
