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
| Projects · Files | Open your project workspaces, and the screen that gathers uploaded files, generated files, working documents and artifacts. |
| Conversation list | Lists **Pinned** and then **Recent** conversations. **All conversations** opens the history screen. Icons show the type of each item. Use the `…` menu on an item to pin it, rename it, remove it from a project or delete it. |
| Credits this month | The credits you have left. Select it to open the usage screen. Models marked **Free** don't use credits. |
| Account menu | Customize (agents, skills and connections), History, Settings (including memory), Usage, Feedback & issues, Keyboard shortcuts, Developer tools (Agent setup, API access), the Manage menu (administrators), Sign out. |

## Choosing a screen and using the composer

Select a screen from the **Chat · Report · Sheet · Slides** chips in the middle of the screen and enter your request. Create images and audio from the **+** menu in Chat ([Images and audio](../write/media)). **Sheet** creates tables and calculations as an Excel file ([Sheets](../write/sheet)). Chat is for questions and answers. With Report and Slides, you confirm the structure first and then the document is written.

When you select Report or Slides, a **Format** chip appears in the composer. It also appears when you reopen an empty conversation. Reports are created as HWP (the default) or Word files, and slides as PowerPoint files. **Start with a blank document** opens an empty file first. If you attach a PowerPoint or Word form, the document is written on that form. If the project or agent has default form files, a **Project form** chip appears next to the **Format** chip. Select ✕ to leave it out of this conversation only. The structure is selected automatically based on your request ([Format and design](../chat/starters.md)). The addresses `/new/report?format=hwp` and `/new/slides?format=pptx` open with the format already selected. [Writing reports](../write/report) · [Writing slides](../write/slides)

:::tip When you ask for a document in Chat
If you ask for a document in Chat, for example "Write a report" or "Make a slide deck", **the conversation switches automatically to a new one for that task.** Conversations with agents stay in Chat, and so do requests about existing content, such as "Summarize this" or "Review this".
:::

### Composer features and where they apply

![Composer](/img/guide/composer.png)

| Feature | Description | Applies to |
|---|---|---|
| **+** | A menu with attachments, web search, and image and audio creation. Agents, skills and connections are under **Show more**. On a phone, it opens from the bottom of the screen. | — |
| Attach files or photos | Uploads files. You can also drag and drop files or paste them. Long text you paste is attached as a **Pasted text** chip. | The whole conversation |
| Web search: Auto · Always · Off | Set the web search mode. **Always** or **Off** appears as a chip in the composer. | That conversation. New conversations start with **Auto** |
| Create image · Create audio | Makes an image or audio from the next message you send. Shown only in Chat, if the administrator has turned it on. | That message |
| 🎤 Voice input | Converts speech to text. Shown only when a speech recognition model is available. | That input |
| Agents | Select an agent to start a new conversation with it. | — |
| Skills | Select up to three skills to apply to the conversation. | The whole conversation |
| Connections | Turn connected services on or off. Shown when you have one. | Your whole account |
| Model name ▾ | Select the model to use. | That conversation. Select **Save as default** to use it for new conversations |
| ↑ · ■ | Sends the request or stops generation. | — |

Items currently applied (project, format, form, skills and attachments) appear as chips above the composer. Select × to remove one.

## Buttons at the top right

The buttons here are **Share** (on the conversation screen), **Install app** (installs KloudChat as an app in supported browsers), **EN** (switches the language) and a light/dark mode button. On a phone, **Install app**, **EN** and the mode button are at the top of the left menu, and the conversation screen has a **New chat** button at the top right. The mode button switches between light and dark. At first, the screen follows your system setting.

## Mobile

The home screen does not show the **Report · Sheet · Slides** chips, because these files cannot be edited directly on a phone. To create one, ask in Chat, for example "Write a report" or "Make it an Excel file". You can read and download the files on your phone, and ask for changes in the conversation.

Select **+** in the composer to open attachments, web search, and image and audio creation from the bottom of the screen. Agents and skills are under **Show more**. The model name next to **+** opens the model list and the reasoning effort from the bottom. The model list shows only each model's name, whether it is internal or external, and whether it is free. For prices and context sizes, see the model list on a wider screen. The microphone is to the left of the send button. Hold it while you speak and release it to enter the text, or tap it to keep listening until you tap again. The processing details of an answer are collapsed as "Processing details (n)".

![Mobile home screen](/img/guide/mobile-home.png)
![Mobile conversation screen](/img/guide/mobile-chat.png)
