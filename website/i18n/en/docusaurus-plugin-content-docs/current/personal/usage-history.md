---
title: Usage and conversation history
---

# Usage and conversation history

Check your credit usage and clean up past conversations.

## Usage

Go to **Usage** in the account menu.

![Usage screen](/img/guide/usage.png)

- See your remaining credits and allowance for this month, choose a period, and view the daily trend of credits or responses.
- Usage is broken down **by model**, **by feature** (Chat, Report, Slides, Image, API keys and so on) and **by API key**. Requests sent with an API key are added to this month's credits and to each breakdown within a few minutes, and count toward the same monthly limit.
- Audio transcription is shown separately in seconds, and source indexing in chunks.

## Credits

Credits are the unit of model usage. How they're calculated depends on the type.

| Type | Billing unit |
|---|---|
| Text | Per 1,000 tokens. Input and output are counted separately. |
| Image | Per image |
| Audio | Per call |

Models marked **Free** don't use credits. Most of them are internal models, but models that an external service offers free of charge are also marked **Free**. Requests to those models are sent outside your organization, so check the model list for the **External provider** label as well.

Credits reset to the allowance on the 1st of each month and don't carry over. If you use them all, you can't use models that cost credits, such as external models, until the next refill. **Free** models still work. Artifacts you've already created are kept. If you stop a request, its usage is recorded as an estimate.

## Conversation history

Go to **History** in the account menu.

![Conversation history screen](/img/guide/history.png)

- Browse all your conversations by date and search them by title and content.
- Choose **Select all** for the listed conversations and then **Delete selected**, or use **Delete all conversations**. You're asked to confirm first.
- Deleting a conversation also deletes the artifacts and share links created in it. Projects and memory are kept.
- If the administrator has set a retention period, conversation text past that period is deleted automatically. Usage totals are kept. The administrator sets how long the access log is kept separately.
