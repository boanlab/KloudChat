---
title: Conversation basics
---

# Conversation basics

On the home screen, select **Chat**, enter a request and press `Enter`. The answer appears as it's generated. If you turn streaming off in settings, the answer appears all at once when it's complete.

![A conversation answered from an attached document](/img/guide/chat-with-file.png)

## Parts of an answer

![The processing steps expanded](/img/guide/steps-open.png)

| Element | Details |
|---|---|
| Answered · Web search · … | The steps taken to generate the answer. For reports and slides, it shows what was done instead, such as "Wrote the report". Expand it to see steps such as using attachments, earlier attachments, applying personalization, referring to memory, searching the web, reading documents, running code and searching files. Files that were only partly used or couldn't be read also appear here. |
| Processing details badge | Shows the model Super Agent selected and why, whether personal data was masked, and which model actually answered. On mobile, it collapses to "Processing details (n)". |
| Usage | Shows the model name, input and output tokens, and credits. Free models are marked **Free**. You can hide this in Settings → Preferences. |
| Sources | When a web search runs, numbers such as `[1]` appear in the text, with a list of sources below. |

Copy and rating (👍 · 👎) buttons are below the answer.

## Stopping and resuming generation

While an answer is being generated, the send button changes to ■ **Stop**. If you stop, what's been generated so far is saved and usage is recorded as an estimate. Generation continues even if you close or refresh the browser tab, so you can come back later to see the finished answer.

Reports and slides work the same way. If you **stop** while one is being written, the unfinished document isn't saved and only the usage so far is recorded. The outline you approved appears again, so you can generate from it as is or edit it. If the connection drops, you see "The connection was lost, but writing is still in progress." and the document opens when it's done. Only one answer or document is written at a time in a conversation. If you send a message to the same conversation from another tab, it isn't accepted until the current work finishes.

## When generation fails

The answer area shows **Retry** and **Use another model** buttons. **Use another model** applies a different model to that request only.

## Editing a sent message

In Chat, select **Edit message** (the pencil icon) next to a message you sent. The composer shows **Editing message · Sending continues in a new conversation** and fills in the original text and attachments. When you send the edited message, the answer is generated in a **new conversation** that copies everything before that message. The original conversation is kept as is. Select **Cancel edit** or press `Esc` to stop editing. You can't edit while an answer is being generated.

## Keeping conversation context

In the same conversation, earlier questions, answers and attached files stay available, so you can ask short follow-ups such as "So what happens next?" or "Explain that in more detail". When you change topics, select **New chat** in the sidebar. Answers are more accurate when earlier context isn't mixed in.

## Voice input {#dictating-a-request}

Use the 🎤 button in the composer. It appears only when your organization's speech recognition model (the internal Whisper) is available. You can use it in these ways:

| Method | What it does |
|---|---|
| 🎤 button or `Ctrl+Shift+M` | The recording is converted to text in the composer. Edit it, then send. |
| Hold `Space` in an empty composer and speak | When you release the key, the recognized text is entered in the composer. It isn't sent automatically. This works only when **Dictate with the Space bar** is on under Settings → Preferences. |
| Phone: the 🎤 in place of the send button when the composer is empty | Hold it while you speak, and release it to enter the text. If you tap it, it listens until you tap again. Neither way sends the message automatically. Once there's text, the send button comes back. |

Recordings aren't stored. If there's no microphone or no permission, you see "The microphone isn't available". A recording with no speech isn't converted to text, and you see "No speech detected".

## Voice conversation

Select the voice conversation button (the waveform icon) in the composer to ask questions by voice and listen to the answers. It appears only when the internal Whisper and an internal speech model are available.

- When you finish speaking, your words are sent as a question and the answer is read paragraph by paragraph. Tables and code aren't read aloud. You're told that they're on the screen.
- If you speak while an answer is being read, reading stops and it listens again. If sound from the speaker reaches the microphone and stops the reading, hold the **Hold to talk** button while you speak.
- Select a voice under **Voice** in the panel. Your choice is kept for next time.
- Recordings and the text read aloud are processed only by internal models and are never sent outside. The internal Whisper transcribes your speech, and an internal speech model reads the answer aloud. Your question is answered by the same model as in an ordinary chat.
- To end the conversation, select ✕ in the panel.

## Managing conversations

- Use the `…` menu on a sidebar item to rename, pin, remove from a project or delete. The title is generated automatically after the first answer.
- A new conversation is deleted automatically if you leave the screen without sending anything.
- **Deleting a conversation also deletes the artifacts and share links created in it.** Projects and memory are kept.
- To clean up several conversations at once, go to **History** in the account menu. [Usage and conversation history](../personal/usage-history)

## Adjusting answer length

KloudChat answers start with the conclusion and leave out introductions, repeated explanations and closing summaries. If you need more detail, add conditions such as "in detail" or "include examples" to your request, or describe the length you want under **How to respond** in [Personalization](../personal/settings#personalization).
