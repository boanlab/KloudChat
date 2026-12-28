import { ChevronDown, ExternalLink, KeyRound } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { PageBody } from '@/components/layout/AppShell'
import { Badge, Button, Card, Dropdown, MenuItem } from '@/components/ui'
import { ShellSnippet, envCommands } from '@/components/ShellSnippet'
import { TopBar } from '@/components/layout/TopBar'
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
export function AgentSetupPage() {
  const t = useT()
  const { models } = useStore()
  const base = `${window.location.origin}/llm`

  const chat = models.filter((m) => m.kinds.includes('chat'))
  const [picked, setPicked] = useState<string | null>(null)
  const model = chat.find((m) => m.id === picked) ?? chat[0]
  const modelId = model?.id ?? 'local/qwen3.8-27b'
  const key = `<${t('발급받은 키')}>`
  const shellNote = {
    linux: t('이 터미널 창에서만 유효합니다. 계속 사용하려면 ~/.bashrc 또는 ~/.zshrc에 추가하세요.'),
    mac: t('이 터미널 창에서만 유효합니다. 계속 사용하려면 ~/.bashrc 또는 ~/.zshrc에 추가하세요.'),
    windows: t('PowerShell 명령입니다. 이 창에서만 유효합니다. cmd.exe에서는 set 이름=값 형식을 사용하세요.'),
  }

  return (
    <>
      <TopBar left={<span className="text-base font-medium">{t('AI 에이전트 연동')}</span>} />
      <PageBody>
        <h1 className="text-2xl font-semibold tracking-tight">{t('AI 에이전트 연동')}</h1>
        <p className="mt-1 text-base text-muted">
          {t('Claude Code·Codex 같은 코딩 에이전트를 키로 연결합니다.')}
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
            {t('선택한 모델 이름이 아래 설정에 자동으로 입력됩니다.')}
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
          <h2 className="text-base font-medium">Claude Code</h2>
          <p className="mt-1 mb-2 text-base text-muted">{t('Anthropic API 형식을 사용합니다.')}</p>
          <ShellSnippet
            commands={envCommands([
              ['ANTHROPIC_BASE_URL', base],
              ['ANTHROPIC_AUTH_TOKEN', key],
              ['ANTHROPIC_MODEL', modelId],
            ])}
            note={shellNote}
          />
        </section>

        <section className="mt-5">
          <h2 className="text-base font-medium">{t('Codex · OpenAI 호환 도구')}</h2>
          <p className="mt-1 mb-2 text-base text-muted">
            {t('OpenAI API 형식을 사용합니다. 주소 끝에 /v1을 꼭 포함하세요.')}
          </p>
          <ShellSnippet
            commands={envCommands([
              ['OPENAI_BASE_URL', `${base}/v1`],
              ['OPENAI_API_KEY', key],
              ['OPENAI_MODEL', modelId],
            ])}
            note={shellNote}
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
            <li>{t('키를 폐기하면 즉시 사용할 수 없습니다. 도구 설정에서도 키를 제거하세요.')}</li>
          </ul>
        </section>
      </PageBody>
    </>
  )
}
