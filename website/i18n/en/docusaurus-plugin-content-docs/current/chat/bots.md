---
title: Sharing a chatbot
---

# Sharing a chatbot

Share an agent that answers in chat as a **chatbot** so other people can ask it questions. A chatbot uses the instructions, sources, checks and answer model (an internal model) it had when you shared it. Answers use the credits of the person who shared it, and questions follow the same policies as if that person had typed them.

Data is handled the same way as in any conversation:

- During busy times, an external model may answer.
- A chatbot's sources count as internal material. If the administrator has turned on **Process internal material with internal models only**, a chatbot with sources uses internal models only.
- When **Personal data protection for external models** is on, an internal model answers questions that contain personal data, without a confirmation dialog. If personal data masking is on and the chatbot's model may switch to an external one, the personal data is masked first.

If the internal model set as the answer model is no longer available, the chatbot pauses.

## Sharing

Select **Share** at the top of your agent's page. Before you share, you can review:

- The answer model ("Answer model: model name"). If the model can switch to an external one, you also see "When demand is high, an external model may answer." The first available internal model is used, in this order: the agent's own model, the chat default, and the administrator's internal models for personal data. If no internal model is available, you can't share the chatbot.
- Features a chatbot doesn't use: your memory, personalization, other files and projects, MCP servers, web search, creating documents and slides, and skills used **when needed**. A chatbot uses only **Search knowledge** and **Calculation**. Skills set to **Always** apply as part of the instructions.
- Values in the sources that look like personal data (mobile numbers, email addresses and so on). Remove or check them before you share.
- A warning if there are no sources. **Add source** takes you to the agent's **Sources**. You can share without sources, but the chatbot then answers only from its instructions.

In the dialog, you only choose who to share with. For "Anyone with the link" or "Anyone", you also set a **Daily credit limit**, which is 3,000 by default. Everything else, such as the name, greeting, suggested questions and retention period, starts with default values. You can change them after sharing, under **Settings** on the dashboard.

After you share, each scope shows its status, **Open** or **Pending**. Until it's approved, send the address only to people in your organization. You're notified when it's approved.

## Sharing scope {#who-can-use-it}

| Scope | Who can use it | Available |
|---|---|---|
| Your organization | Signed-in members of your organization. Members see it as a **shared agent** | Right away |
| Anyone with the link | Anyone with the address, without signing in. It isn't listed anywhere | After administrator approval |
| Anyone | Anyone, without signing in. It's listed on the public chatbot page (`/b`) and may appear in search results | After administrator approval |

- To share with "Anyone with the link" or "Anyone", you must set a **Daily credit limit** (3,000 by default). When the day's usage reaches the limit, the chatbot pauses until the next day.
- Members can use the chatbot while the request is awaiting approval. In the scope list on the dashboard, the scope shows as **Pending**, and you can cancel the request with **Withdraw request**.
- If a request is rejected, the administrator's reason appears next to that scope. The chatbot keeps answering within its previous scope.
- Narrowing the scope (Anyone → Anyone with the link → Your organization) takes effect right away, without approval.

## Versions and approval

After you edit the agent, go to **Settings** → **Versions** on the dashboard and select **Share new version** to update the chatbot. If something's wrong, you can go back to an earlier version.

If a chatbot is open to people who aren't signed in, an administrator must approve a new version before it answers. Until then, the approved version keeps answering, and the new version shows as **Pending** in the version list. Going back to a previously approved version takes effect right away.

## Channels: other sites, API, MCP

A chatbot open to people who aren't signed in can also be used through the channels below. Turn them on or off under **Channels** on the dashboard's **Integrations** tab. The tab shows only the channels available for the current scope and tells you which scope the others need. A channel you turn on opens after an administrator approves it. Turning one off takes effect right away.

| Channel | What it does | Required scope |
|---|---|---|
| Embed on other sites | Adds the chat window to your own sites, such as your organization's website | Anyone |
| API | Calls the chatbot from your service or program with an OpenAI-compatible API | Anyone with the link, Anyone |
| MCP | Connects the chatbot as a tool in AI tools such as Claude | Anyone with the link, Anyone |

- **Embed on other sites**: Enter the addresses of the sites (starting with `https://`, up to 10) and send the request. Once it's approved, paste the one-line embed code just before `</body>` on your site. A chat button appears in the lower-right corner and opens the chat window (full screen on a phone). The chat appears only on approved sites, and people using it there are always treated as visitors who aren't signed in.
- **API and MCP**: On the dashboard's **Integrations** tab, create a key that works only for this chatbot. The key is shown only once, so store it somewhere safe. When you **revoke** a key you no longer use, it's blocked immediately.
  - Call the API at `/api/bots/v1/chat/completions` with the chatbot's address as `model`. Only checked answers are sent, so even with `stream` on, the answer arrives after it's complete. Cited sources are in `kloudchat.citations` in the response.
  - Connect MCP at `/api/bots/mcp/<chatbot address>` with the same key. It provides one tool, `ask`.
  - Questions sent with a key have per-minute and daily limits for that key. The daily credit limit and the chatbot's overall limits also apply.
- The **Integrations** tab and the statistics on **Overview** show the number of questions by channel (chatbot page, other sites, API, MCP).
- If an administrator turns off public access or the scope is narrowed, channels that the new scope doesn't allow are closed too.

## What the owner can see

The dashboard (**Chatbot** → **Manage** on your agent's page) shows:

- Statistics on **Overview**: questions, conversations, visitors, frequent topics, unanswered questions (with personal data masked) and 👍👎 ratings.
- **Visitor conversations**: Only conversations that visitors sent with **Send to owner** are shown, with personal data masked. If **Conversation access** is on, you can also see conversations held after the visitor consents. Turn it on only for chatbots where you need to review conversations, such as counseling or complaints.
- **Allow copying** under **Settings**: Off (locked) by default. When it's on, members can copy the chatbot as their own agent, including its instructions. Leave it off to keep the instructions private.
- Visitors appear as "Visitor ABC123" instead of by name, along with whether they're signed in. Select **Block this visitor** on a visitor conversation to stop them from asking more questions. You can unblock them under **Settings** → **Blocked visitors**.

When an administrator views conversations to look into abuse, the date and reason appear under **Administrator access log** on **Overview**.

When a chatbot is paused (credits used up, paused by an administrator and so on) or an administrator processes your request, a count appears next to **Customize** in the sidebar.

## When the owner opens the chatbot

When you open your own chatbot's address, you see it as visitors do, with a **Preview** bar at the top. If the link isn't open outside your organization yet, the bar shows why (awaiting approval or rejected). Select **Go to the dashboard** to manage the chatbot.

An agent's card under Customize shows its sharing scope as a badge ("Your organization", "Your organization · Link: pending approval" and so on). Select it to open the dashboard.

## For members of your organization

Other members see a chatbot shared with your organization (including one shared with "Anyone") as an agent. There's no separate chatbot menu.

- It's listed with its owner's name under **Customize** → **Agents** → **Explore**, in **Shared agents**. Agents shared with your organization are in the same place, and an agent that's shared both ways is listed once.
- In the composer, select it under **+** → **Agents** → **Shared agents**, below your own agents.
- Select **Use now** or the name to chat on the chatbot page. Answers use the credits of the person who shared it.
- Chatbots are locked by default, so you can only select **Use now**. **Add** appears only on chatbots whose owner turned on **Allow copying**. It copies the instructions and settings of the shared version as your own agent. Sources (knowledge files) aren't copied. Even if copying is allowed, you can't copy an agent whose instructions are private. A locked chatbot shows a lock instead of **Add**.

## For visitors

- The first screen shows the greeting and suggested questions. To ask a question, visitors must accept the notice above the composer ("Conversations are processed under the owner's account and deleted after N days. Don't enter personal information."). **Details** shows the full notice, including the retention period and whether the owner can view conversations. It also states: "Answers are generated by AI and, depending on demand, may be provided through an external AI service."
- If someone who isn't signed in opens an address that isn't open yet (including a link awaiting approval), they see only "Not available right now". They aren't told that approval is pending.
- Visitors who aren't signed in can return to their conversations only through a cookie in the same browser. If they clear their cookies, they can't open past conversations again. They can't upload files or download artifacts.
- Questions have per-minute and daily limits for each person, each address (for visitors who aren't signed in) and the whole chatbot. You can lower the limits under **Settings** → **Limits** on the dashboard.
- Conversations are deleted when the retention period (30 days by default) has passed since the last question.
- If you switch to another conversation under **My conversations** while an answer is being written, writing continues and the answer is there when you come back. If the connection drops, your question is kept and you receive the finished answer.
- **My conversations** shows the 50 most recent conversations first. Select **Show more** to see the rest.
