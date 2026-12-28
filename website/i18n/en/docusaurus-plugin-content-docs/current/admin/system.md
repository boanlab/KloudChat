---
title: System settings
---

# System settings

**System settings** in the Manage menu has eight tabs. Changes take effect as soon as you save them, without a restart.

## Proxy

Set the **KloudLLM gateway address** and **KloudLLM app key** of the model gateway (KloudLLM, a server that connects multiple models in one place). Models (LiteLLM) are reached at `/litellm` under that address. Enter a **LiteLLM address** only to override this. If you leave it empty, the `LITELLM_BASE_URL` environment variable is used or, if that isn't set, `/litellm` under the gateway address. The badge next to it shows where the current value comes from (**Custom** · **Uses gateway address** · **Environment variable LITELLM_BASE_URL** · **Default**). The app key is the one issued by `manage.sh app create --name kloudchat --admin` in KloudLLM. Don't enter KloudLLM's master key. The app key is stored encrypted and isn't shown again. **Test connection** confirms the number of connected models. If the app key was created without `--admin`, you'll see "Connected, but this app key can't create user accounts and keys." **Refresh model list** reloads the list, and **Revert to environment variables** resets the settings. Per-user keys are created in the app's KloudLLM team (the `litellm.team_id` setting, or the app key's team if not set), so the budget and limits set for the app in KloudLLM apply to them. The speech recognition key is reissued when the gateway address or app key changes, or when the gateway rejects it. If models are listed as hidden because they have no price information, enter their prices in the gateway.

## Models

Set the model used for each kind of work when the user hasn't selected one. The values in the server's settings file (`.env`) are used only once, at installation. After that, the values saved on this screen take priority.

- **Default model for each screen**: the default for chat, reports, sheets, slides, images and audio. For chat, reports, sheets and slides, you can also select **Super Agent** or **Super Agent (internal only)** at the top of the list. Super Agent (internal only) uses internal models only. New installations start with Super Agent. With Super Agent, a model is selected for each question from the table on the **Routing** tab. If the table has no available model, the previously selected model is used. You must select a default for chat and images, and for audio if any audio models are available. If you leave reports, sheets or slides empty, they use the chat default. Default models are never selected by price. If the image or audio default is missing or unavailable, the screen tells users they can't generate anything until they select a model. A model the user selects always takes priority, and agents without a model of their own use the screen's default.
- **Supporting tasks**: titles, memory, summaries and code writing (`run_code`) don't have their own model setting. They use the models set for "Simple questions" and "Code" in the Super Agent table on the **Routing** tab. Because these tasks read the conversation, only internal models are used, even if an external model is set. A **May switch to external** model may switch to an external model during busy times, but never in an internal-only conversation.
- **Reasoning**: sets whether internal and external models each reason before answering. Reasoning makes judgments more accurate but adds tens of seconds to several minutes to each call. Both are off by default.

### Internal models included by default

Models come from KloudLLM. Models whose names start with `local/` are internal models. If the same model is linked on an external service (OpenRouter), it is labeled **May switch to external** and may switch to the external model during busy times.

Requests never switch to an external model in these cases:

- Internal-only conversations and Super Agent (internal only)
- Requests processed by the internal models for personal data
- Requests covered by **Process internal material with internal models only**
- Requests with an image

Shared chatbots follow the same rules as any conversation. For details, see [Choosing a model](../chat/models.md#busy).

| Model | Jobs |
|---|---|
| `local/qwen3.8-flash` | Default chat model; everyday questions, code, and reports and slides in the Super Agent table, and its internal-only column; titles, memory and summaries; vision model for text recognition |
| `local/qwen3.8-27b` | Default model for reports and slides when Super Agent isn't used |

You can change all of them on this tab and on the **Routing** and **Features** tabs.

## Routing

The routing settings are described in [Policy and routing](policy#super-agent).

## Features

- **Features**: Turn reports, slides, images, audio and sheets on or off. Chat is always on. Turning a feature off removes it from the menu, and users can't start new conversations for it. Images and audio work only if the gateway has models for them. If you turn them on without a model, users see a message that they can't generate anything.
- **Offer Super Agent as an API model**: lets API keys call `kloudchat/super-agent` and `kloudchat/super-agent-strict-local` (on by default). [API and coding tools](../api#super-agent-models)
- **Integrations**: Enter one **Tools gateway** address (the gateway of the tools bundle, `docker-compose.tools.yml`), or a separate address for each feature (web search · page fetching · code execution · deep research · knowledge search · text recognition (OCR)). You can run **Test connection** for one feature or for all of them. Voice input and transcription of audio and video files use KloudLLM's Whisper (`local/whisper-large-v3`), so they don't need an address. With a knowledge search (indexing) address, agent sources and conversation attachments are searched by vector. Without one, they're searched by keyword only.
- **Text recognition (OCR)**: Recognizes the text on scanned PDF pages and in photos of documents. Set whether it's on, the recognition method (OCR engine + vision model · OCR engine only · Vision model only), the vision model, and the maximum number of pages per document (300 by default). Only internal models that can read images can be selected as the vision model. Page images are never sent outside. When both are used, the engine reads first, and the vision model reads only the pages with a low score or a table again. If the two results differ, the page is marked "Needs review". Without an OCR engine address, PDF pages can't be recognized, and only photos are processed, using the vision model. The number of pages is recorded in usage as "n pages recognized" (0 credits).

Web search always uses strict safe search. For search engine settings, see `docs/tools.md` in the repository.

## Branding

Set the service name, the contact email (used by the contact link on the approval waiting screen; if left empty, the first administrator's address is used) and the logo (PNG, JPG or WebP up to 2 MB, no SVG; you can reset it to the default). Changing the service name also changes the browser tab icon to the matching initials.

## Email

Set the SMTP host, port, security, account and sender address, and the service address used in email links (**Use current address** fills it in). Then check the setup with **Send test email**. Once this is set up, a password reset link appears on the sign-in screen and you can turn on email verification.

## Sign-up

- **Sign-up mode**: Approval required / Immediate access / Closed. The value selected on this screen takes priority over `KCHAT_SIGNUP_MODE` in `.env`.
- **Allowed email domains**: Separate multiple domains with commas. Subdomains must be entered separately.
- **Email verification**: Has no effect without a mail server.
- **Monthly credits for new accounts**: The monthly credits granted at sign-up or approval. You can change them for each account when you approve it.

## MCP servers

You manage the list of MCP servers under **Customize** › **MCP servers** › **My MCP servers**, not on a System tab. After an administrator adds a server and selects **Share with your organization** under **Share** on its detail screen, it's listed in the store with an **Official** badge. Only administrators can add or share servers that run a command (stdio). An administrator's servers have these additional fields:

- **Shared variables**: Everyone who uses the server gets the same values. Enter integration addresses as placeholders such as `${TOOLS_SEARCH_URL}` (`${TOOLS_STT_URL}` is KloudLLM's LiteLLM address). Saved values aren't shown again, so enter one only to change it.
- **Variable for the gateway key** and **Tool at that address**: `TOOLS_GATEWAY_KEY` is passed only when the selected variable is that tool's address. If you select transcription, a key that works only with the speech recognition model is passed as `WHISPER_API_KEY` instead (YouTube transcript uses this method).
- **Provide to everyone by default**: The server is installed right away for all active users, and for anyone who signs up or is approved later. Users can turn it off but can't delete it. A server that needs credentials from each user can't be provided by default.
- **Show in store**: When this is off, the server isn't listed in the store, but people who already installed it can keep using it.

Time, YouTube transcript and Deep research are provided by default. If you stop sharing a server, it stops working for everyone who uses it, so you're asked to confirm first when someone is using it.

## Management outside the System tabs

- **Usage** screen: charts by period (7, 30 or 90 days, or a **Custom range**), views by model, screen and user (sortable and searchable), CSV export, and storage. Under storage, you can check disk usage and clean up orphaned files. When storage is full, files are cleaned up automatically, oldest first.
- **Store**: Agents shared by an administrator account have an **Official** badge, and skills show the name of the person who shared them. Built-in skills belong to the first administrator account and are shared with everyone from the start. Administrators can edit them or stop sharing them under **Customize** › **Skills**, like any other skill. Edited skills aren't overwritten by new versions. Unedited skills, and users' unedited copies, get the new versions. Built-in skills hidden from the lists (used only as parts of other features) are visible to administrators only when **Show hidden** is on.
- **Performance** screen: calls, output tokens, latency and error rate for each model, requests in progress, and API replica and host metrics. Items over their thresholds are marked as warning or overload. The first screen is a dashboard with status verdicts, key figures, and calls and latency by model. Select a figure to open host or model trends. The state of GPU nodes and model servers is shown in KloudLLM. Thresholds are set with the API container's `PERF_*` environment variables.
- Settings that depend on the deployment, such as the trusted proxy range and the file size limit, are configured with environment variables rather than on screen. See "Deployment settings and product settings" in `docs/configuration.md` in the repository.
