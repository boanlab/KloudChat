---
title: System settings
---

# System settings

**System settings** in the Manage menu has seven tabs. Changes take effect as soon as you save them, without a restart.

## Proxy

Set the **KloudLLM gateway address** and **KloudLLM app key** of the model gateway (KloudLLM, a server that connects multiple models in one place). Models (LiteLLM) are reached at `/litellm` under that address. Enter a **LiteLLM address** only to override this. If you leave it empty, the `LITELLM_BASE_URL` environment variable is used or, if that isn't set, `/litellm` under the gateway address. The badge next to it shows where the current value comes from (**Custom** · **Uses gateway address** · **Environment variable LITELLM_BASE_URL** · **Default**). The app key is the one issued by `manage.sh app create --name kloudchat --admin` in KloudLLM. Don't enter KloudLLM's master key. The app key is stored encrypted and isn't shown again. **Test connection** confirms the number of connected models. If the app key was created without `--admin`, you'll see "Connected, but this app key can't create user accounts and keys." **Refresh model list** reloads the list, and **Revert to environment variables** resets the settings. Per-user keys are created in the app's KloudLLM team (the `litellm.team_id` setting, or the app key's team if not set), so the budget and limits set for the app in KloudLLM apply to them. The speech recognition key is reissued when the gateway address or app key changes, or when the gateway rejects it. If models are listed as hidden because they have no price information, enter their prices in the gateway.

## Models

Set the model used for each kind of work when the user hasn't selected one. The values in the server's settings file (`.env`) are used only once, at installation. After that, the values saved on this screen take priority.

- **Default model for each screen**: the default for chat, reports, sheets, slides, images and audio. You must select a default for chat and images, and for audio if any audio models are available. If you leave reports, sheets or slides empty, they use the chat default. Default models are never selected by price. If the image or audio default is missing or unavailable, the screen tells users they can't generate anything until they select a model. A model the user selects always takes priority, and agents without a model of their own use the screen's default.
- **Supporting tasks**: titles, memory, summaries and code writing (`run_code`) don't have their own model setting. They use the first internal model among the chat, report and slides defaults, or `local/qwen3.8-flash` if there is none. Because these tasks read the conversation, only internal models are used. A **May switch to external** model may switch to an external model during busy times, but never in an internal-only conversation.
- **Reasoning**: sets whether internal and external models each reason before answering. Reasoning makes judgments more accurate but adds tens of seconds to several minutes to each call. Both are off by default.

### Resetting users' models {#reset-user-models}

Use this after models are changed or removed in KloudLLM. It shows, for each removed model, how many users, conversations and agents still have it saved. Save the default models above first, then reset.

- **Reset removed models only**: returns only what has a removed model saved to the defaults. Other choices are kept.
- **Reset all users**: clears every default model users chose and returns them to the administrator's defaults. Existing conversations and agents change only if they use a removed model.

After a reset, users follow the default models, including later changes to them, and can choose another model at any time. A reset can't be undone and is recorded in the audit log. Screens that are already open show it after a refresh.

If KloudLLM can't be reached, removed models can't be determined, so nothing is reset.

### Internal models included by default

Models come from KloudLLM. Models whose names start with `local/` are internal models. If the same model is linked on an external service (OpenRouter), it is labeled **May switch to external** and may switch to the external model during busy times.

Requests never switch to an external model in these cases:

- Internal-only conversations
- Requests processed by the internal models for personal data
- Requests covered by **Process internal material with internal models only**
- Requests with an image

For details, see [Choosing a model](../chat/models.md#busy).

| Model | Jobs |
|---|---|
| `local/qwen3.8-flash` | Default chat model; titles, memory, summaries and code writing; vision model for text recognition |
| `local/qwen3.8-27b` | Default model for reports and slides |

You can change all of them on this tab and on the **Features** tab.

## Features

- **Features**: Turn reports, slides, images, audio and sheets on or off. Chat is always on. Turning a feature off removes it from the menu, and users can't start new conversations for it. Images and audio work only if the gateway has models for them. If you turn them on without a model, users see a message that they can't generate anything.
- **Integrations**: Enter one **Tools gateway** address (the gateway of the tools bundle, `docker-compose.tools.yml`), or a separate address for each feature (web search · page fetching · code execution · deep research · knowledge search · text recognition (OCR)). You can run **Test connection** for one feature or for all of them. Voice input and transcription of audio and video files use KloudLLM's Whisper (`local/whisper-large-v3`), so they don't need an address. With a knowledge search (indexing) address, agent sources and conversation attachments are searched by vector. Without one, they're searched by keyword only.
- **Text recognition (OCR)**: Recognizes the text on scanned PDF pages and in photos of documents. Set whether it's on, the recognition method (OCR engine + vision model · OCR engine only · Vision model only), the vision model, and the maximum number of pages per document (300 by default). Only internal models that can read images can be selected as the vision model. Page images are never sent outside. When both are used, the engine reads first, and the vision model reads only the pages with a low score or a table again. If the two results differ, the page is marked "Needs review". Without an OCR engine address, PDF pages can't be recognized, and only photos are processed, using the vision model. The number of pages is recorded in usage as "n pages recognized" (0 credits).

Web search always uses strict safe search. For search engine settings, see `docs/tools.md` in the repository.

## Sign-up

- **Sign-up mode**: Approval required / Immediate access / Closed. The value selected on this screen takes priority over `KCHAT_SIGNUP_MODE` in `.env`.
- **Allowed email domains**: Separate multiple domains with commas. Subdomains must be entered separately.
- **Email verification**: Has no effect without a mail server.
- **Monthly credits for new accounts**: The monthly credits granted at sign-up or approval. You can change them for each account when you approve it.

### Google sign-in

Lets people sign up and sign in with a Google account. Enter the **Allowed email domains** and the **service address** on the Email tab first; it can't be turned on without them.

1. Turn on **Sign up and sign in with Google**, then copy the redirect URI shown.
2. In the Google Cloud console, create an OAuth client for a **Web application** and add the copied address under **Authorized redirect URIs**. If only your members will use it, set the consent screen's user type to **Internal**.
3. Enter the client ID and secret, then save. **Continue with Google** appears on the sign-in screen.

For registering the app at Google, getting the keys and fixing errors step by step, see [Set up Google sign-in](./google-sign-in.md).

- Only Google accounts from the allowed domains can sign up, and the sign-up mode (approval required, immediate access or closed) applies the same way.
- The account must be managed by an organization through Google Workspace. A personal Google account that someone registered with an institution's address can't be used. `gmail.com` works only if you list it as an allowed domain.
- If an account with the same email already exists, the user signs in with its password once to link it. An account an administrator created is linked right away if its password hasn't been changed yet.
- Allowed domains are checked only at sign-up. To stop someone who already has an account, suspend it under **Manage users**.

## Terms & notices

Write and publish the privacy policy, terms of use, personal data collection notice and AI use guide. Each comes with a Korean and an English draft that reflects your current policy settings (conversation and audit log retention, internal material, personal data masking). Only administrators can see a document until it's published.

1. Under **To fill in**, enter details such as the institution name and privacy officer. A document with `【 】` items left can't be published. Clear the English text if you don't want to offer one.
2. Check the result with **Preview**, and select **Save as draft** if you need more time. Have your privacy officer or legal team review it before you publish.
3. Set the **Effective date** and select **Publish**. A new version applies from its effective date; the earlier version applies until then. For a later date, **Announce it in advance** shows an important announcement until the day before.

Published documents are linked from the sign-in screen and settings (the collection notice from the sign-up form only), and can be read without signing in. Once the **Terms of use** or **Personal data collection notice** is published, new users must agree to it when they sign up. If **Ask existing users to agree too** is on when you publish (the default), existing users must also agree the next time they sign in or reopen the app after the effective date. Turn it off for fixes that don't change the meaning, such as typos. Screens already in use aren't interrupted, and calls made with API keys aren't asked. The version and date a user agreed to appear in their details under **Manage users**; earlier agreements are in the audit log.

A published version can't be edited, so publish a new version to change it. Earlier versions stay available on the public page. To take back a version published by mistake, select **Unpublish**: it leaves the public page and the version before it applies again. If you change policy settings, check that the documents still match.

## Email

Set the SMTP host, port, security, account and sender address, and the service address used in email links (**Use current address** fills it in). Then check the setup with **Send test email**. Once this is set up, a password reset link appears on the sign-in screen and you can turn on email verification.

## Branding

Set the service name, the contact email (used by the contact link on the approval waiting screen; if left empty, the first administrator's address is used) and the logo (PNG, JPG or WebP up to 2 MB, no SVG; you can reset it to the default). Changing the service name also changes the browser tab icon to the matching initials.

## Connections

You manage the list of services to connect (MCP servers) under **Customize** › **Advanced** › **Connections** › **My services**, not on a System tab. After an administrator adds a server and selects **Share with your organization** under **Share** on its detail screen, it's listed in the store with an **Official** badge. Only administrators can add or share servers that run a command (stdio). An administrator's servers have these additional fields:

- **Shared variables**: Everyone who uses the server gets the same values. Enter integration addresses as placeholders such as `${TOOLS_SEARCH_URL}` (`${TOOLS_STT_URL}` is KloudLLM's LiteLLM address). Saved values aren't shown again, so enter one only to change it.
- **Variable for the gateway key** and **Tool at that address**: `TOOLS_GATEWAY_KEY` is passed only when the selected variable is that tool's address. If you select transcription, a key that works only with the speech recognition model is passed as `WHISPER_API_KEY` instead (YouTube transcript uses this method).
- **Provide to everyone by default**: The server is installed right away for all active users, and for anyone who signs up or is approved later. Users can turn it off but can't delete it. A server that needs credentials from each user can't be provided by default.
- **Show in store**: When this is off, the server isn't listed in the store, but people who already installed it can keep using it.

Time, YouTube transcript and Deep research are provided by default. If you stop sharing a server, it stops working for everyone who uses it, so you're asked to confirm first when someone is using it.

## Management outside the System tabs

- **Manage announcements** screen: Post announcements for everyone. They appear under **Announcements** in the account menu, which shows a dot while any are unread. **Important** ones also appear above every screen until the user closes them or the end date passes. Turn on **Show on the sign-in screen too** to show one to people who aren't signed in. Screens already open show it within five minutes. Editing an announcement doesn't notify people who have read it, so post a new one to tell them again.
- **Usage** screen: charts by period (7, 30 or 90 days, or **Custom**), views by model, screen and user (sortable and searchable), CSV export, and storage. Under storage, you can check disk usage and clean up orphaned files. When storage is full, files are cleaned up automatically, oldest first.
- **Store**: Agents shared by an administrator account have an **Official** badge, and skills show the name of the person who shared them. Built-in skills belong to the first administrator account and are shared with everyone from the start. Administrators can edit them or stop sharing them under **Customize** › **Advanced** › **Skills**, like any other skill. Edited skills aren't overwritten by new versions. Unedited skills, and users' unedited copies, get the new versions. Built-in skills hidden from the lists (used only as parts of other features) are visible to administrators only when **Show hidden** is on.
- **Performance** screen: calls, output tokens, latency and error rate for each model, requests in progress, and API replica and host metrics. Items over their thresholds are marked as warning or overload. The first screen is a dashboard with status verdicts, key figures, and calls and latency by model. Select a figure to open host or model trends. The state of GPU nodes and model servers is shown in KloudLLM. Thresholds are set with the API container's `PERF_*` environment variables.
- Settings that depend on the deployment, such as the trusted proxy range and the file size limit, are configured with environment variables rather than on screen. See "Deployment settings and product settings" in `docs/configuration.md` in the repository.
