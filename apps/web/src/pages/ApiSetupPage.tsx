import { ChevronDown, ExternalLink, KeyRound } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { PageBody } from '@/components/layout/AppShell'
import { Badge, Button, Card, Dropdown, MenuItem } from '@/components/ui'
import { ShellSnippet, Snippet } from '@/components/ShellSnippet'
import { TopBar } from '@/components/layout/TopBar'
import { pickSpeechModel } from '@/lib/speechModel'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'
import type { ModelInfo } from '@/types'

function priceLabel(m: ModelInfo, t: (s: string) => string): string {
  if (m.creditCost === 0 && m.inputCreditCost === 0) return t('무료')
  return t('1k당 {in} / {out}')
    .replace('{in}', m.inputCreditCost.toLocaleString())
    .replace('{out}', m.creditCost.toLocaleString())
}

/** Address and model from the live origin and catalogue. */
export function ApiSetupPage() {
  const t = useT()
  const { models } = useStore()
  const defaultAudio = useStore((s) => s.modelByKind.av)
  const dictationEnabled = useStore((s) => s.dictationEnabled)
  const base = `${window.location.origin}/llm`

  const chat = models.filter((m) => m.kinds.includes('chat'))
  const [picked, setPicked] = useState<string | null>(null)
  const model = chat.find((m) => m.id === picked) ?? chat[0]
  const modelId = model?.id ?? 'local/qwen3.8-27b'

  const openaiSnippet = [
    '# pip install openai',
    '',
    'from openai import OpenAI',
    '',
    'client = OpenAI(',
    `    base_url="${base}/v1",`,
    `    api_key="<${t('발급받은 키')}>",`,
    ')',
    '',
    'reply = client.chat.completions.create(',
    `    model="${modelId}",`,
    '    messages=[{"role": "user", "content": "안녕하세요"}],',
    ')',
    'print(reply.choices[0].message.content)',
  ].join('\n')

  // Speech stays inside: the internal Whisper and a strict-local speech model, never an outside one.
  const speech = pickSpeechModel(models, defaultAudio)
  const speechSnippet = [
    ...(dictationEnabled
      ? [
          `# ${t('전사: 내부 Whisper 모델')}`,
          'with open("question.wav", "rb") as f:',
          '    heard = client.audio.transcriptions.create(model="whisper-1", file=f, language="ko")',
          'print(heard.text)',
        ]
      : []),
    ...(dictationEnabled && speech ? [''] : []),
    ...(speech
      ? [
          `# ${t('읽어 주기: 내부 음성 모델, WAV 형식')}`,
          'spoken = client.audio.speech.create(',
          `    model="${speech.id}",`,
          `    voice="${speech.voices?.[0] ?? 'sohee'}",`,
          '    input="오늘 날씨는 맑습니다.",',
          '    response_format="wav",',
          ')',
          'spoken.write_to_file("answer.wav")',
        ]
      : []),
  ].join('\n')

  const streamSnippet = [
    'stream = client.chat.completions.create(',
    `    model="${modelId}",`,
    '    messages=[{"role": "user", "content": "짧은 자기소개 부탁해"}],',
    '    stream=True,',
    ')',
    'for chunk in stream:',
    '    print(chunk.choices[0].delta.content or "", end="", flush=True)',
  ].join('\n')

  const litellmSnippet = [
    '# pip install litellm',
    '',
    'from litellm import completion',
    '',
    'reply = completion(',
    `    model="openai/${modelId}",  # openai/ ${t('접두사로 프로토콜을 지정')}`,
    `    api_base="${base}/v1",`,
    `    api_key="<${t('발급받은 키')}>",`,
    '    messages=[{"role": "user", "content": "안녕하세요"}],',
    ')',
    'print(reply.choices[0].message.content)',
  ].join('\n')

  const curlSnippet = [
    `curl ${base}/v1/chat/completions \\`,
    `  -H "Authorization: Bearer <${t('발급받은 키')}>" \\`,
    '  -H "Content-Type: application/json" \\',
    `  -d '{"model": "${modelId}", "messages": [{"role": "user", "content": "ping"}]}'`,
  ].join('\n')

  // PowerShell: backtick continues; `curl` aliases Invoke-WebRequest, hence curl.exe.
  const curlPowershell = [
    `curl.exe ${base}/v1/chat/completions \``,
    `  -H "Authorization: Bearer <${t('발급받은 키')}>" \``,
    '  -H "Content-Type: application/json" `',
    `  -d '{"model": "${modelId}", "messages": [{"role": "user", "content": "ping"}]}'`,
  ].join('\n')

  return (
    <>
      <TopBar left={<span className="text-base font-medium">{t('API 연동')}</span>} />
      <PageBody>
        <h1 className="text-2xl font-semibold tracking-tight">{t('API 연동')}</h1>
        <p className="mt-1 text-base text-muted">
          {t('OpenAI·LiteLLM SDK를 사용해 이 서비스의 모델을 코드에서 호출합니다.')}
        </p>

        <Card className="mt-6 flex flex-wrap items-center gap-3 p-4">
          <KeyRound size={18} className="text-muted" />
          {/* Phone: button below. */}
          <div className="min-w-0 flex-1 basis-56">
            <p className="text-base font-medium">{t('먼저 키를 발급하세요')}</p>
            <p className="text-base text-muted">
              {t('키는 발급 직후 한 번만 표시되며 다시 확인할 수 없습니다.')}
            </p>
          </div>
          <Link to="/settings/keys">
            <Button>
              {t('API 키 발급')} <ExternalLink size={14} />
            </Button>
          </Link>
        </Card>

        <section className="mt-6">
          <h2 className="text-base font-medium">{t('모델 선택')}</h2>
          <p className="mt-1 mb-2 text-base text-muted">
            {t('선택한 모델 이름이 아래 예제에 자동으로 입력됩니다.')}
          </p>
          <Dropdown
            className="min-w-[360px]"
            trigger={() => (
              <button className="flex w-full items-center gap-2 rounded-control border border-line px-3 py-2 text-left text-base transition-colors hover:bg-elevated">
                <span className="min-w-0 flex-1 truncate">
                  {model ? model.label : t('사용 가능한 모델 없음')}
                </span>
                {model && <Badge>{priceLabel(model, t)}</Badge>}
                <ChevronDown size={14} className="shrink-0 text-faint" />
              </button>
            )}
          >
            {chat.map((m) => (
              <MenuItem key={m.id} onClick={() => setPicked(m.id)}>
                <span className="flex min-w-0 flex-1 items-center gap-2">
                  <span className="min-w-0 flex-1 truncate">{m.label}</span>
                  <span className="shrink-0 text-xs text-faint">{priceLabel(m, t)}</span>
                </span>
              </MenuItem>
            ))}
          </Dropdown>
          <p className="mt-2 font-mono text-sm text-muted">{modelId}</p>
        </section>

        <section className="mt-6">
          <h2 className="text-base font-medium">Python · OpenAI SDK</h2>
          <p className="mt-1 mb-2 text-base text-muted">
            {t('base_url만 이 서비스 주소로 변경하면 됩니다.')}
          </p>
          <Snippet text={openaiSnippet} />
        </section>

        <section className="mt-5">
          <h2 className="text-base font-medium">{t('스트리밍')}</h2>
          <p className="mt-1 mb-2 text-base text-muted">
            {t('긴 답변을 생성되는 대로 받습니다. 위에서 만든 client를 그대로 사용합니다.')}
          </p>
          <Snippet text={streamSnippet} />
        </section>

        {(dictationEnabled || speech) && (
          <section className="mt-5">
            <h2 className="text-base font-medium">{t('음성')}</h2>
            <p className="mt-1 mb-2 text-base text-muted">
              {t('녹음과 텍스트는 내부 모델에서만 처리되며 외부로 전송되지 않습니다.')}
            </p>
            <Snippet text={speechSnippet} />
          </section>
        )}

        <section className="mt-5">
          <h2 className="text-base font-medium">Python · LiteLLM SDK</h2>
          <p className="mt-1 mb-2 text-base text-muted">
            {t('이미 LiteLLM을 사용하는 코드에 적합합니다.')}
          </p>
          <Snippet text={litellmSnippet} />
        </section>

        <section className="mt-5">
          <h2 className="text-base font-medium">{t('바로 확인')}</h2>
          <p className="mt-1 mb-2 text-base text-muted">
            {t('코드를 작성하기 전에 명령 한 줄로 키와 주소를 확인합니다.')}
          </p>
          <ShellSnippet
            commands={{ linux: curlSnippet, mac: curlSnippet, windows: curlPowershell }}
            note={{ windows: t('PowerShell에서 curl은 Invoke-WebRequest의 별칭이므로 curl.exe를 사용하세요.') }}
          />
        </section>

        <section className="mt-6">
          <h2 className="text-base font-medium">{t('알아 두기')}</h2>
          <ul className="mt-2 space-y-1.5 text-base text-muted">
            <li>
              {t('이 키의 사용량은 사용량 화면의 API 키 항목에 따로 집계됩니다.')}{' '}
              <Link to="/usage" className="underline">
                {t('사용량')}
              </Link>
            </li>
            <li>
              {t('월 한도는 계정 단위로 적용됩니다. 키를 추가해도 한도는 늘어나지 않습니다.')}
            </li>
            <li>
              {t('임베딩도 같은 주소를 사용합니다: client.embeddings.create(model="local/bge-m3", input=[...])')}
            </li>
            <li>{t('폐기한 키는 즉시 사용할 수 없습니다. 코드에서도 키를 제거하세요.')}</li>
          </ul>
        </section>
      </PageBody>
    </>
  )
}
