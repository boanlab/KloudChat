---
title: Home screen layout
---

# Home screen layout

When you sign in, the home screen opens. Find past conversations in the sidebar on the left, and start new work in the center.

![Home screen](/img/guide/home.png)

## Sidebar

| Area | Description |
|---|---|
| Search | Searches past conversations (titles and messages) and artifacts. Shortcut `Ctrl+K`. |
| New chat | Opens the home screen to start new work. Shortcut `Alt+Shift+N`. |
| Projects · Artifacts · Files · Customize | Open your project workspaces, the artifacts you've created, your uploaded and generated files, and the place to manage agents (including ones others have shared), skills and MCP servers. |
| Conversation list | Lists **Pinned** and then **Recent** conversations. **All conversations** opens the history screen. Icons show the type of each item. Use the `…` menu on an item to rename it, pin it, remove it from a project or delete it. |
| Credits this month | The credits you have left. Select it to open the usage screen. Models marked **Free** don't use credits. |
| Account menu | Customize, History, Agent setup, API access, Usage, Settings (including memory), Feedback & issues, Keyboard shortcuts, the Manage menu (administrators), Sign out. |

## Choosing a screen and using the composer

Select a screen from the **Chat · Report · Slides · Image · Audio · Sheet** chips above the composer and enter your request. Image and Audio appear only if the administrator has turned them on. **Sheet** creates tables and calculations as an Excel file ([Sheets](../write/sheet)). Example requests for the selected screen appear below the chips. Chat is for questions and answers. With Report and Slides, you confirm the structure first and then the document is written.

When you select Report or Slides, a **Format** chip appears in the composer. It also appears when you reopen an empty conversation. Reports are created as HWP (the default) or Word files, and slides as PowerPoint files. **Start with a blank document** opens an empty file first. If you attach a PowerPoint or Word form, the document is written on that form. If the project or agent has default form files, a **Project form** chip appears next to the **Format** chip. Select ✕ to leave it out of this conversation only. The structure is selected automatically based on your request ([Format and design](../chat/starters.md)). The addresses `/new/report?format=hwp` and `/new/slides?format=pptx` open with the format already selected. [Writing reports](../write/report) · [Writing slides](../write/slides)

:::tip When you ask for a document in Chat
If you ask for a document in Chat, for example "Write a report" or "Make a slide deck", **the conversation switches automatically to a new one for that task.** Conversations with agents stay in Chat, and so do requests about existing content, such as "Summarize this" or "Review this".
:::

### Composer features and where they apply

![Composer](/img/guide/composer.png)

| Feature | Description | Applies to |
|---|---|---|
| **+** | A menu with attachments, skills, web search, MCP servers and agents. On a phone, it opens from the bottom of the screen. | — |
| Attach files or photos | Uploads files. You can also drag and drop files or paste them. Long text you paste is attached as a **Pasted text** chip. | The whole conversation |
| 🎤 Voice input | Converts speech to text. Shown only when a speech recognition model is available. | That input |
| Skills | Select up to three skills to apply to the conversation. | The whole conversation |
| Web search: Auto · Always · Off | Set the web search mode. **Always** or **Off** appears as a chip in the composer. | That request. Resets to Auto in a new conversation |
| MCP servers | Turn the MCP servers you've installed on or off. | Your whole account |
| Agents | Select an agent to start a new conversation with it. | — |
| Model name ▾ | Select the model to use. | On the home screen, your account default. During a conversation, that conversation |
| ↑ · ■ | Sends the request or stops generation. | — |

Items currently applied (project, format, form, skills, attachments and the Auto state) appear as chips above the composer. Select × to remove one.

## Example requests and work in progress

- **Example requests**: Shows example requests for the screen selected above the composer (Chat, Report, Slides and so on). When you select one, it's entered in the composer but not sent. To use an agent, go to **+** → **Agents** in the composer. [Agents and skills](../chat/agents)

## Buttons at the top right

The buttons here are **Share** (on the conversation screen), **Install app** (installs KloudChat as an app in supported browsers), **EN** (switches the language) and a light/dark mode button. The mode button switches between light and dark. At first, the screen follows your system setting.

## Mobile

Select **+** in the composer to open attachments, skills, web search, MCP servers and agents from the bottom of the screen. When the composer is empty, a microphone appears in place of the send button. Hold it while you speak and release it to enter the text, or tap it to keep listening until you tap again. The processing details of an answer are collapsed as "Processing details (n)".

![Mobile home screen](/img/guide/mobile-home.png)
![Mobile conversation screen](/img/guide/mobile-chat.png)
