---
title: Choosing a model
---

# Choosing a model

Select the model name on the right of the composer to open the list. If more than eight models are available, a **Search models** box also appears.

![The model picker list](/img/guide/model-picker.png)

## What the model list shows

| Label | Description |
|---|---|
| **Internal only** | Runs only on your organization's servers, and your questions and files are never sent outside. Page reading and connections aren't available. Web search depends on the administrator's policy and only the search terms are sent. |
| **May switch to external** | Normally runs on your organization's servers. During busy times, it may switch to the same model on an external service (OpenRouter). [Switching to an external model during busy times](#busy) |
| **External provider** | An external service provides the model, so requests are sent outside your organization. |
| Price | Input and output credits per 1,000 tokens, or **Free** |
| Context | How much can be processed at once |
| 👁 · 🔧 | Image recognition supported · Tool calling supported |

The same model can also be listed separately as **External provider** when an external service offers it. Check the label before you select one.

## Internal-only conversations

To keep external models out of a conversation, turn on **Internal-only conversation** in the model picker. The conversation then uses internal models only and never switches to an external one, even during busy times.

- You can turn it on in an existing chat, report, sheet or slides conversation. It doesn't appear on the home screen before the first message.
- If the conversation was using an external model, it moves to the default internal model.
- The model list shows internal models only, labeled **Internal only**. Even if another setting names an external model, an internal model answers in this conversation.
- You can turn it on at any time, but not off once you have received an answer. The message "Internal only can't be turned off once the conversation has started. To use external models, start a new conversation." explains why.

## Switching to an external model during busy times {#busy}

**May switch to external** models switch only when demand is so high that your organization's servers can't accept the request. Other errors never cause a switch. The same applies to chat answers, each step of writing a report or slides (drafting, revising, self-review), supporting tasks such as images and research, and titles and summaries.

Requests never switch to an external model in these cases:

- Internal-only conversations, and conversations using an **Internal only** model
- Requests with internal material, when the administrator has turned on **Process internal material with internal models only**
- Requests with an attached image
- Reports and slides containing personal data, which an internal model writes under **Personal data protection for external models**

These requests wait briefly for capacity. If they still can't be processed, you see "We couldn't answer because of high demand. This conversation uses internal models only. Try again in a moment."

Anything an external model answers is charged at that model's price and counted as external usage.

When an external model answers in place of a **May switch to external** model, a **Switched to external model** badge appears above the answer. If another internal model answers, the badge reads **Switched to another model**. Hover over the badge to see the model you selected and the one that answered. The administrator's audit log records this as **Answered with a different model**.

## Run details (ⓘ)

Select the **ⓘ** at the end of a model's row to open its run details. Hovering doesn't open it. With the keyboard, press Enter. To close it, select anywhere outside or press Esc. It shows the quantization (how much the model's weights were compressed), KV cache, serving engine and version, maximum context, whether the provider is pinned and offers ZDR, and what the model is allowed to run on (such as disclosed quantization or a ZDR endpoint). Only information from the gateway is shown. If the provider doesn't disclose the quantization, it reads **Not disclosed**. If details are available, the row has one short chip (such as `NVFP4` or `Provider: KT`).

The **ⓘ** below an answer (next to the provider name) shows the provider and quantization of the model that actually answered, whether the request switched to another model, and the call settings (temperature, top_p, seed, max_tokens, reasoning effort). For the system prompt, only a hash is shown, not the text. Everyone who can see the answer can see these details.

## Setting the reasoning effort {#the-reasoning-chip}

Select the model name, then use **Reasoning** under the list to choose how deeply the model reasons before it answers. It's available in Chat, Report and Slides. **Fast** or **Deep** is shown next to the model name.

| Option | What it does |
|---|---|
| **Auto** (default) | Answers with the model's default reasoning. |
| **Fast** | Turns reasoning off. If a model's reasoning can't be turned off, it answers at its lowest effort. |
| **Deep** | Answers at the highest effort the model supports. |

- Your choice is saved with the conversation. It's kept when you reopen the conversation or open it on another device. **Regenerate** answers again with the option the question was sent with.
- If you choose an option on the home screen, it applies to new conversations you start on that screen.
- If the selected model's reasoning can't be changed, **Reasoning** isn't shown and the model answers with **Model default**.
- The usage below an answer shows the option you chose and the effort actually used, such as "Deep · high". **Reasoning on** means reasoning was turned on for an internal model. **Model default** means no effort was specified.
- Changing the reasoning effort doesn't change the model. If its reasoning can't be changed, the usage shows "not adjustable on this model".
- With **Deep**, answers take longer and external models can use more credits. The difference is larger for reports and slides because they're written in several steps.

## Scope of a model selection

- A model you select applies to **that conversation** only, including when you select it on the home screen before you start.
- **Save as default** at the bottom of the model list saves the model to your account as the **default model** for that screen, such as Chat, Reports, or Slides. It applies when you sign in from another device, and you can also change it in Settings → Preferences.
- An agent conversation uses the model set for the agent. An agent without its own model (**Default model**) uses the default model for that screen.
- If the administrator limits which models an account can use, only the allowed models are shown.

