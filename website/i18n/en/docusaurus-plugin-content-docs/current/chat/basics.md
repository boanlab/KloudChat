---
title: Conversation basics
---

# Conversation basics

On the home screen select **Chat**, enter a request, and press `Enter`. The answer is generated in real time. If you turn streaming off in settings, the answer appears all at once after it is complete.

![A conversation answered from an attached document](/img/guide/chat-with-file.png)

## Parts of an answer

![The processing steps expanded](/img/guide/steps-open.png)

| Element | Details |
|---|---|
| Answered · N steps | The steps the answer went through. Reports and slides name what was done instead, such as "Wrote the report". Expand it to see steps such as using attachments, carrying over attachments from earlier turns, applying personalization settings, referring to memory, searching the web, reading documents, running code, and searching files. Files that were truncated or could not be read also appear here. |
| Processing detail badge | Shows the model Super Agent picked and why, whether personal data was masked, and which model actually answered. On mobile it collapses to "n processing details". |
| Usage line | Shows the model name, input and output tokens, and credits. Free models are marked **Free**. You can hide this line in Settings → Preferences. |
| Sources | When a web search runs, numbers in the form `[1]` appear in the text and a source list appears below it. |

Copy and rating (👍 · 👎) buttons sit below the answer.

## Stopping and resuming generation

While an answer is being generated, the send button changes to ■ **Stop**. If you stop, the content generated so far is saved and usage is recorded as an estimate. Generation continues on the server even if you close or refresh the browser tab, so you can return later and see the finished answer.

Reports and slides work the same way. If you stop one while it is being written, the half-written document is not saved, only the usage so far is recorded, and the outline you approved comes back so you can generate it again or change it. If the connection drops while it is being written, the screen says the server is still writing and opens the finished document when it is done. A conversation writes one answer or document at a time, so a message sent to the same conversation from another tab is refused until the earlier one finishes.

## When generation fails

The answer area shows **Retry** and **Another model** buttons. **Another model** applies a different model to that request only.

## Editing a sent message

In Chat, select **Edit message** (the pencil icon) next to a message you sent. The composer shows **Editing a message · sending continues in a new conversation** and fills in the original text and attachments. When you send the edited text, the answer is generated in a **new conversation** that copies everything before that message. The original conversation stays as it was. Use **Cancel edit** or `Esc` to stop editing. You cannot edit while an answer is being generated.

## Keeping conversation context

Within the same conversation, earlier questions, answers, and attached files stay available. Short follow-ups such as "So what happens next?" or "Explain that in more detail" work fine. When the topic changes, press **New chat** in the sidebar. Earlier context does not mix in, so the answer is more accurate.

## Dictating a request

Use the 🎤 button in the composer. It appears only where the administrator has connected a **speech transcription** server. There are two ways to use it.

| Method | What it does |
|---|---|
| 🎤 button or `Ctrl+Shift+M` | The recording is converted to text and placed in the composer. Edit it, then send. |
| Hold `Space` in an empty composer and speak | On release the words are typed into the composer, not sent. Works only with **Hold Space to dictate** on under Settings → Preferences. |
| Phone: the 🎤 in the send button's place when the composer is empty | Hold it to talk and let go to type it in. A short tap listens until you tap again. Neither sends. Once there is text, the send button comes back. |

Recordings are not stored. If there is no microphone or no permission, the message "Microphone is unavailable" appears. A quiet recording with nothing said is not turned into text; it says "Nothing was heard" instead.

## Voice conversation

The voice conversation button (the waveform icon) in the composer lets you ask aloud and hear the answer. It appears only where the administrator has connected a speech transcription server and an internal speech model.

- When you finish speaking, your words are sent as the question, and the answer is read paragraph by paragraph. Tables and code are not read aloud; it only says they are on the screen.
- Start talking while it reads and it stops to listen. If the speaker's sound reaches the microphone and stops it on its own, hold **Hold to talk** while you speak.
- Pick the reading voice under **Voice** in the panel. Your choice is kept for next time.
- Recordings and the text read aloud never leave the organisation: transcription uses the internal Whisper and reading uses an internal speech model only. The model that answers is the same as in an ordinary chat.
- Press ✕ in the panel to end it.

## Managing conversations

- Use the `…` menu on a sidebar item to rename, pin, remove from a project, or delete. The title is generated automatically after the first answer.
- A new conversation with nothing sent is deleted automatically when you leave the screen.
- **Deleting a conversation also deletes the artifacts and share links created in it.** Projects and memory are kept.
- To tidy up several conversations at once, use the account menu → **Conversation history**. [Usage and conversation history](../personal/usage-history)

## Adjusting answer length

KloudChat answers are designed to lead with the conclusion and to skip introductions, repeated explanation, and closing summaries. If you need a more detailed answer, add conditions such as "in detail" or "include examples" to your request. You can also describe the length you want under **Answer style** in [Personalization](../personal/settings#personalization).
