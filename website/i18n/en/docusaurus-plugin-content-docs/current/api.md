---
title: API and coding tool integration
---

# API and coding tool integration

You can call the models your organization runs from your own code or from a coding tool. The account menu has two screens for this, **API access** and **Agent setup**.

## API access {#api-integration}

![API access](/img/guide/api-setup.png)

1. Create a key under Settings → **API keys**.
2. Follow the examples on the screen. There are examples for the OpenAI SDK, streaming, the LiteLLM SDK (`openai/` prefix), curl and embeddings.
3. For the model name, use **the id shown in the model list** exactly as it appears.

```bash
# Linux / macOS, OpenAI-compatible
export OPENAI_BASE_URL="https://<service-address>/llm/v1"
export OPENAI_API_KEY="<your-api-key>"
```

```powershell
# Windows PowerShell
$env:OPENAI_BASE_URL = "https://<service-address>/llm/v1"
$env:OPENAI_API_KEY = "<your-api-key>"
```

Requests sent with a key appear on the usage screen and in this month's credits within a few minutes, listed as **API keys** in the breakdown by screen. Requests to free models are also counted. If the account is limited to certain models, the same limit applies to its keys.

## Reasoning effort

For models that reason, you can set the reasoning effort. Send `reasoning_effort` in the OpenAI format, `reasoning.effort` in the Responses API, or `thinking` in the Anthropic format.

```bash
curl "$OPENAI_BASE_URL/chat/completions" \
  -H "Authorization: Bearer $OPENAI_API_KEY" -H "Content-Type: application/json" \
  -d '{"model": "z-ai/glm-5.3-flash", "reasoning_effort": "low",
       "messages": [{"role": "user", "content": "..."}]}'
```

Each model supports different levels. Check the `reasoning` field of each model in `GET /llm/v1/models`.

```json
{"id": "z-ai/glm-5.3-flash", "reasoning": {"efforts": ["low", "high", "max"], "default": "max", "mandatory": true}}
```

| Field | Description |
|---|---|
| `efforts` | The supported levels, lowest first |
| `default` | The level used when you don't send one |
| `mandatory` | When `true`, reasoning can't be turned off. A request to turn it off (`none`, or `thinking` set to `disabled`) uses the lowest level instead. |

A model whose `reasoning` is `null` has no reasoning levels. For an internal model whose reasoning can be turned on and off, `none` turns it off and any other value turns it on. Other models ignore the value. A level that isn't in the list is treated as the closest one. Higher levels use more output tokens and credits.

## Super Agent models

Send `kloudchat/super-agent` as the model name to have the model and reasoning effort selected automatically for each question. `kloudchat/super-agent-strict-local` answers with internal models only. Both are for chat requests (one request, one answer) and don't support reports or slides. You can find both IDs under Settings → **API keys** and in `GET /llm/v1/models`.

```bash
curl "$OPENAI_BASE_URL/chat/completions" \
  -H "Authorization: Bearer $OPENAI_API_KEY" -H "Content-Type: application/json" \
  -d '{"model": "kloudchat/super-agent", "messages": [{"role": "user", "content": "Hello"}]}'
```

```python
from openai import OpenAI

client = OpenAI(base_url="https://<service-address>/llm/v1", api_key="<your-api-key>")
reply = client.chat.completions.create(
    model="kloudchat/super-agent",
    messages=[{"role": "user", "content": "Hello"}],
)
print(reply.choices[0].message.content)
```

The `model` field in the response is the ID you sent. The model that actually answered is in `kloudchat.route`. When streaming, it's included once, in the usage chunk. The `X-KloudChat-Route` response header has the same information.

```json
{"model": "kloudchat/super-agent",
 "kloudchat": {"route": {"model": "local/qwen3.8-flash", "row": "simple", "effort": "none", "strictLocal": false, "fallback": false}}}
```

| Field | Description |
|---|---|
| `model` | The model that actually answered |
| `row` | The row of the rules table that was used |
| `effort` | The reasoning effort applied |
| `strictLocal` | `true` when the answer was internal only; `false` when a **May switch to external** model or an external model answered |
| `fallback` | `true` when another model answered instead of the one the rule chose |
| `twinOf` | Present only when a `local/` model switched to an external model because of high demand. It names the model originally selected; `model` is then the external model that answered, and `fallback` is `true` |

When you call `chat/completions`, `/v1/messages` or `/responses` with a `local/` model and demand is too high to accept the request (KloudLLM `429 local_saturated`), the request is retried once with the same model on OpenRouter. The `X-KloudChat-Twin` response header shows which model answered, and usage is charged at that model's price. Other errors never cause a switch.

To prevent switching to an external model, replace `local/` in the model name with `strict-local/`, for example `strict-local/qwen3.8-flash`. During busy times, it returns `429` right away instead of waiting.

`kloudchat/super-agent` also switches to an external model when demand for its chosen model is high, and adds `twinOf` to `route`. Requests sent to an internal model because of personal data, and requests routed to an internal-only model, never switch. `kloudchat/super-agent-strict-local` always uses internal models only.

If you send `tools`, only models that support function calling are used. If the request contains personal data, it's processed by an internal model or the data is masked before sending. `-strict-local` returns `503 strict_local_unavailable` when no internal model is available. If an administrator turns this feature off, both IDs return `404 model_not_found`.

## Speech (transcription and reading aloud)

You can use the same key for speech in the OpenAI format. Recordings and text are **processed only by internal models** and are never sent outside. Requests that name an external model are refused.

| Route | What it does | Model |
|---|---|---|
| `POST /llm/v1/audio/transcriptions` | Recording → text | The internal Whisper (`local/whisper-large-v3`). `model` must be a name that contains `whisper`, such as `whisper-1` |
| `POST /llm/v1/audio/speech` | Text → WAV | An internal speech model available to the account (such as `local/qwen3-tts`) |

```python
from openai import OpenAI

client = OpenAI(base_url="https://<service address>/llm/v1", api_key="<your API key>")

with open("question.wav", "rb") as f:
    heard = client.audio.transcriptions.create(model="whisper-1", file=f, language="ko")
print(heard.text)

spoken = client.audio.speech.create(
    model="local/qwen3-tts", voice="sohee", input="It is sunny today.", response_format="wav",
)
spoken.write_to_file("answer.wav")
```

- For transcription, `response_format` can be `json` (default), `text` or `verbose_json`. A recording with no speech returns an empty `text`.
- Reading aloud supports `wav` only, and `input` can be up to 2,000 characters. Long text is generated sentence by sentence and joined into one file. If the model doesn't support the `voice` you send, its default voice is used.
- The speech models you can use are listed in `GET /llm/v1/models` and in the example on the **API access** screen. If you send another model, you get `404 model_not_found` along with the models you can use.
- Reading aloud has limits on requests per minute and on simultaneous requests (`429 rate_limit_exceeded`). Usage is counted in seconds under **API keys** on the usage screen.
- Audio inside a chat request (`input_audio`) isn't supported. Use the speech routes above.

## Agent setup {#ai-agent-integration}

![Agent setup](/img/guide/agent-setup.png)

This screen shows how to connect coding agents such as Claude Code and Codex to your organization's models. Create a key, select a model, then copy the commands from the tab for your operating system (Linux · macOS · Windows).

| Tool | Environment variables |
|---|---|
| Claude Code | `ANTHROPIC_BASE_URL=https://<service-address>/llm`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_MODEL` |
| Codex · OpenAI-compatible | `OPENAI_BASE_URL=https://<service-address>/llm/v1`, `OPENAI_API_KEY`, `OPENAI_MODEL` |

Note that the Anthropic-format address has no `/v1` while the OpenAI-format address includes it.

:::tip Environment variable scope
`export` and `$env:` apply only to the current terminal session. To keep them, add them to `~/.bashrc` or `~/.zshrc`. If another project uses a separate OpenAI key, use separate terminals so the values don't conflict.
:::

## Key management

- The key is shown only once, when you create it. If you lose it, create a new one.
- Revoke keys you no longer use under Settings → API keys.
- Don't enter a key in a conversation or a document.
