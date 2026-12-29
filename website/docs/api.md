---
title: API와 코딩 도구 연동
---

# API와 코딩 도구 연동

우리 조직에서 운영하는 모델을 직접 작성한 코드나 코딩 도구에서 호출할 수 있습니다. 계정 메뉴에 **API 연동**과 **AI 에이전트 연동** 두 화면이 있습니다.

## API 연동

![API 연동](/img/guide/api-setup.png)

1. 설정 → **API 키**에서 키를 발급합니다.
2. 화면에 제시된 예제를 참고합니다. OpenAI SDK, 스트리밍, LiteLLM SDK(`openai/` 접두사), curl, 임베딩 예제가 제공됩니다.
3. 모델 이름은 **모델 목록에 표시된 id** 를 그대로 사용합니다.

```bash
# Linux / macOS — OpenAI 호환
export OPENAI_BASE_URL="https://<서비스 주소>/llm/v1"
export OPENAI_API_KEY="<내 API 키>"
```

```powershell
# Windows PowerShell
$env:OPENAI_BASE_URL = "https://<서비스 주소>/llm/v1"
$env:OPENAI_API_KEY = "<내 API 키>"
```

키로 보낸 요청은 몇 분 안에 사용량 화면과 이번 달 크레딧에 반영되며, 화면별 사용량에서는 **API 키** 항목으로 표시됩니다. 무료 모델 요청도 요청 수로 집계됩니다. 계정에 설정된 허용 모델 제한이 키에도 동일하게 적용됩니다.

## 추론 단계

추론 모델은 추론 강도를 단계로 설정할 수 있습니다. OpenAI 형식에서는 `reasoning_effort`, Responses API에서는 `reasoning.effort`, Anthropic 형식에서는 `thinking` 을 보냅니다.

```bash
curl "$OPENAI_BASE_URL/chat/completions" \
  -H "Authorization: Bearer $OPENAI_API_KEY" -H "Content-Type: application/json" \
  -d '{"model": "z-ai/glm-5.3-flash", "reasoning_effort": "low",
       "messages": [{"role": "user", "content": "..."}]}'
```

모델마다 지원하는 단계가 다릅니다. `GET /llm/v1/models` 의 각 모델에 포함된 `reasoning` 을 확인하세요.

```json
{"id": "z-ai/glm-5.3-flash", "reasoning": {"efforts": ["low", "high", "max"], "default": "max", "mandatory": true}}
```

| 필드 | 설명 |
|---|---|
| `efforts` | 지원하는 단계(낮은 순서) |
| `default` | 단계를 보내지 않았을 때 적용되는 단계 |
| `mandatory` | `true` 이면 추론을 끌 수 없습니다. 끄도록 요청하면(`none`, `thinking` 의 `disabled`) 가장 낮은 단계가 적용됩니다. |

`reasoning` 이 `null` 인 모델은 추론 단계를 구분하지 않습니다. 추론을 켜고 끌 수 있는 내부 모델은 `none` 이면 끄고 그 밖의 값이면 켜며, 그 외 모델은 보낸 값을 무시합니다. 목록에 없는 단계를 보내면 가까운 단계로 처리됩니다. 단계가 높을수록 출력 토큰과 크레딧이 늘어납니다.

## Super Agent 모델

`kloudchat/super-agent` 를 모델 이름으로 보내면 질문에 맞는 모델과 추론 단계가 자동으로 선택됩니다. `kloudchat/super-agent-strict-local` 은 내부 모델로만 답변합니다. 두 모델은 채팅 요청에만 사용할 수 있으며(요청 하나에 답변 하나), 보고서와 슬라이드는 지원하지 않습니다. 두 id 는 설정 → **API 키** 와 `GET /llm/v1/models` 에서 확인할 수 있습니다.

```bash
curl "$OPENAI_BASE_URL/chat/completions" \
  -H "Authorization: Bearer $OPENAI_API_KEY" -H "Content-Type: application/json" \
  -d '{"model": "kloudchat/super-agent", "messages": [{"role": "user", "content": "안녕하세요"}]}'
```

```python
from openai import OpenAI

client = OpenAI(base_url="https://<서비스 주소>/llm/v1", api_key="<내 API 키>")
reply = client.chat.completions.create(
    model="kloudchat/super-agent",
    messages=[{"role": "user", "content": "안녕하세요"}],
)
print(reply.choices[0].message.content)
```

응답의 `model` 에는 보낸 id 가 그대로 표시되며, 실제로 답변한 모델은 `kloudchat.route` 에서 확인할 수 있습니다. 스트리밍에서는 usage 청크에 한 번 포함되며, 응답 헤더 `X-KloudChat-Route` 에도 같은 내용이 있습니다.

```json
{"model": "kloudchat/super-agent",
 "kloudchat": {"route": {"model": "local/qwen3.8-flash", "row": "simple", "effort": "none", "strictLocal": false, "fallback": false}}}
```

| 필드 | 설명 |
|---|---|
| `model` | 실제로 답변한 모델 |
| `row` | 선택된 규칙 표의 행 |
| `effort` | 적용한 추론 단계 |
| `strictLocal` | 내부 전용으로 답변했으면 `true`. **외부 전환 가능** 모델이나 외부 모델이 답변했으면 `false` |
| `fallback` | 규칙에서 정한 모델 대신 다른 모델이 답변했으면 `true` |
| `twinOf` | 이용량이 많아 `local/` 모델에서 외부 모델로 전환되었을 때만 포함되며, 원래 선택된 모델을 나타냅니다. 이때 `model` 은 실제로 답변한 외부 모델, `fallback` 은 `true` 입니다 |

`local/` 모델로 `chat/completions`, `/v1/messages`, `/responses` 를 호출했을 때 이용량이 많아 처리할 수 없으면(KloudLLM `429 local_saturated`), OpenRouter의 같은 모델로 전환해 한 번 더 요청합니다. 답변한 모델은 응답 헤더 `X-KloudChat-Twin` 에서 확인할 수 있으며, 요금은 그 모델의 단가로 계산합니다. 다른 오류가 발생했을 때는 전환되지 않습니다.

외부 모델로 전환되지 않게 하려면 모델 이름의 `local/` 을 `strict-local/` 로 바꿔 요청하세요(예: `strict-local/qwen3.8-flash`). 이용량이 많으면 대기하지 않고 바로 `429` 를 반환합니다.

`kloudchat/super-agent` 도 선택된 모델의 이용량이 많으면 외부 모델로 전환하고 `route` 에 `twinOf` 를 표시합니다. 개인정보 때문에 내부 모델로 처리하는 요청이나 내부 전용 모델이 선택된 요청은 전환되지 않습니다. `kloudchat/super-agent-strict-local` 은 항상 내부 모델만 사용합니다.

`tools` 를 보내면 함수 호출을 지원하는 모델만 사용합니다. 개인정보가 포함되어 있으면 내부 모델로 처리하거나 개인정보를 가린 뒤 전송합니다. `-strict-local` 에 사용할 내부 모델이 없으면 `503 strict_local_unavailable` 을 반환합니다. 관리자가 이 기능을 끄면 두 id 는 `404 model_not_found` 를 반환합니다.

## 음성 (전사·읽기)

같은 키로 OpenAI 형식의 음성 API 를 사용할 수 있습니다. 녹음과 텍스트는 **내부 모델로만 처리**되며 외부로 전송되지 않습니다. 외부 모델을 지정한 요청은 거절됩니다.

| 경로 | 기능 | 모델 |
|---|---|---|
| `POST /llm/v1/audio/transcriptions` | 음성 → 텍스트 | 내부 Whisper(`local/whisper-large-v3`). `model` 은 `whisper-1` 처럼 `whisper` 가 포함된 이름 |
| `POST /llm/v1/audio/speech` | 텍스트 → WAV | 계정에서 사용할 수 있는 내부 음성 모델 (예: `local/qwen3-tts`) |

```python
from openai import OpenAI

client = OpenAI(base_url="https://<서비스 주소>/llm/v1", api_key="<내 API 키>")

with open("question.wav", "rb") as f:
    heard = client.audio.transcriptions.create(model="whisper-1", file=f, language="ko")
print(heard.text)

spoken = client.audio.speech.create(
    model="local/qwen3-tts", voice="sohee", input="오늘 날씨는 맑습니다.", response_format="wav",
)
spoken.write_to_file("answer.wav")
```

- 전사의 `response_format` 은 `json`(기본값), `text`, `verbose_json` 을 지원합니다. 말소리가 없는 녹음은 빈 `text` 를 반환합니다.
- 읽기는 `wav` 만 지원하며, `input` 은 2,000자까지 입력할 수 있습니다. 긴 텍스트는 문장 단위로 나누어 생성한 뒤 한 파일로 합칩니다. 모델이 지원하지 않는 `voice` 를 보내면 기본 음성으로 읽습니다.
- 사용할 수 있는 음성 모델은 `GET /llm/v1/models` 와 **API 연동** 화면의 예시에서 확인할 수 있습니다. 다른 모델을 보내면 `404 model_not_found` 와 함께 사용할 수 있는 모델을 안내합니다.
- 읽기는 분당 횟수와 동시 요청 수에 한도가 있습니다(`429 rate_limit_exceeded`). 사용량은 사용량 화면의 **API 키** 항목에 초 단위로 집계됩니다.
- 채팅 요청 본문에 오디오를 포함하는 방식(`input_audio`)은 지원하지 않습니다. 위의 음성 경로를 사용하세요.

## AI 에이전트 연동

![AI 에이전트 연동](/img/guide/agent-setup.png)

Claude Code, Codex 등의 코딩 에이전트를 우리 조직의 모델에 연결하는 방법을 안내합니다. 키를 발급하고 모델을 선택한 뒤, 운영체제별 탭(Linux · macOS · Windows)에서 명령을 복사합니다.

| 도구 | 환경 변수 |
|---|---|
| Claude Code | `ANTHROPIC_BASE_URL=https://<서비스 주소>/llm`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_MODEL` |
| Codex · OpenAI 호환 | `OPENAI_BASE_URL=https://<서비스 주소>/llm/v1`, `OPENAI_API_KEY`, `OPENAI_MODEL` |

Anthropic 형식 주소에는 `/v1` 이 없고 OpenAI 형식 주소에는 포함된다는 점에 유의하세요.

:::tip 환경 변수 범위
`export` 와 `$env:` 는 해당 터미널 세션에서만 유효합니다. 지속적으로 사용하려면 `~/.bashrc` 또는 `~/.zshrc` 에 등록하세요. 다른 프로젝트에서 별도의 OpenAI 키를 사용하는 경우 값이 충돌하지 않도록 터미널을 구분해 사용하세요.
:::

## 키 관리

- 키 값은 발급 시 한 번만 표시됩니다. 분실한 경우 새로 발급하세요.
- 사용하지 않는 키는 설정 → API 키에서 폐기하세요.
- 키를 대화창이나 문서에 입력하지 마세요.
