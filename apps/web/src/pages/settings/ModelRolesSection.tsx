import { Cpu } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Button, Card, Field, LoadingState, Select, Switch } from '@/components/ui'
import { ApiError, adminApi, type SystemSettings } from '@/lib/api'
import { useT } from '@/lib/useT'
import { superLaneTitle } from '@/lib/superAgent'
import { useUnsavedMark } from '@/lib/unsaved'

type Roles = NonNullable<SystemSettings['modelRoles']>
type Choice = Roles['choices']['chat'][number]
type ModelKey = 'chat' | 'report' | 'slides' | 'sheet' | 'image' | 'audio'

/** Per surface: label, source list, and what empty means (none: required; `none`: required only while one is served); `superAgent` puts the two Super Agent entries first (chat, report, slides, sheet only). */
const SURFACES: {
  key: ModelKey
  label: string
  from: keyof Roles['choices']
  empty?: string
  none?: string
  superAgent?: boolean
}[] = [
  { key: 'chat', label: '챗 기본 모델', from: 'chat', superAgent: true },
  { key: 'report', label: '보고서 기본 모델', from: 'report', empty: '챗 기본 모델 사용', superAgent: true },
  { key: 'slides', label: '슬라이드 기본 모델', from: 'slides', empty: '챗 기본 모델 사용', superAgent: true },
  { key: 'sheet', label: '시트 기본 모델', from: 'sheet', empty: '챗 기본 모델 사용', superAgent: true },
  { key: 'image', label: '이미지 기본 모델', from: 'image' },
  { key: 'audio', label: '오디오 기본 모델', from: 'audio', none: '사용할 수 있는 오디오 모델 없음' },
]

const FIELD: Record<ModelKey, string> = {
  chat: 'modelChat',
  report: 'modelReport',
  slides: 'modelSlides',
  sheet: 'modelSheet',
  image: 'modelImage',
  audio: 'modelAudio',
}

/** Server refusals (`model_image_required`, …). */
function refusal(detail: string, t: (s: string) => string): string {
  if (detail === 'model_chat_required') return t('챗 기본 모델을 선택하세요.')
  if (detail === 'model_image_required') return t('이미지 기본 모델을 선택하세요.')
  if (detail === 'model_audio_required') return t('오디오 기본 모델을 선택하세요.')
  if (/^model_\w+_invalid$/.test(detail)) return t('이 작업에 사용할 수 없는 모델입니다. 목록에서 다른 모델을 선택하세요.')
  return t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')
}

/** The Super Agent entries a routed surface's default may be; Korean source text. */
const SUPER_ENTRIES = [
  { id: 'super', label: superLaneTitle('super') },
  { id: 'super_strict', label: superLaneTitle('super_strict') },
] as const

function ModelSelect({
  label,
  hint,
  value,
  choices,
  empty,
  superAgent = false,
  onChange,
}: {
  label: string
  hint?: string
  value: string
  choices: Choice[]
  empty?: string
  superAgent?: boolean
  onChange: (value: string) => void
}) {
  const t = useT()
  const entries = superAgent ? SUPER_ENTRIES : []
  return (
    <Field label={label} hint={hint}>
      <Select value={value} onChange={(e) => onChange(e.target.value)}>
        {entries.map((entry) => (
          <option key={entry.id} value={entry.id}>
            {t(entry.label)}
          </option>
        ))}
        {empty !== undefined && <option value="">{empty}</option>}
        {/* A required job saved empty before it became required: shown as unchosen, not as the first model. */}
        {empty === undefined && !value && (
          <option value="" disabled>
            {t('모델을 선택하세요')}
          </option>
        )}
        {/* Stored model missing from the catalogue stays selectable, so the choice is not misread. */}
        {value && !choices.some((m) => m.id === value) && !entries.some((e) => e.id === value) && (
          <option value={value}>
            {value} · {t('현재 사용 불가')}
          </option>
        )}
        {choices.map((model) => (
          <option key={model.id} value={model.id}>
            {model.label}
          </option>
        ))}
      </Select>
    </Field>
  )
}

/** Model per job and thinking switches. */
export function ModelRolesSection({
  settings,
  onSaved,
  failed = false,
}: {
  settings: SystemSettings | null
  onSaved: () => Promise<void>
  /** The settings fetch failed: the page says so, so no endless loader here. */
  failed?: boolean
}) {
  const t = useT()
  const [models, setModels] = useState<Record<ModelKey, string> | null>(null)
  const [selfHostedThinking, setSelfHostedThinking] = useState(false)
  const [externalThinking, setExternalThinking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Choosing wins over a late fetch.
  const dirty = useRef(false)
  // Also kept as state: in-app links and tab close ask while set.
  const markUnsaved = useUnsavedMark('system.modelroles')
  const markDirty = (on: boolean) => {
    dirty.current = on
    markUnsaved(on)
  }
  const roles = settings?.modelRoles

  useEffect(() => {
    if (!roles || dirty.current) return
    setModels({
      chat: roles.chat,
      report: roles.report,
      slides: roles.slides,
      sheet: roles.sheet,
      image: roles.image,
      audio: roles.audio,
    })
    setSelfHostedThinking(roles.selfHostedThinking)
    setExternalThinking(roles.externalThinking)
  }, [roles])

  // Until the settings answer: a loader, not a blank tab.
  if (!roles || !models) return settings || failed ? null : <LoadingState />

  const touch = () => {
    markDirty(true)
    setSaved(false)
    setError(null)
  }
  const pick = (key: ModelKey) => (value: string) => {
    touch()
    setModels({ ...models, [key]: value })
  }

  const save = async () => {
    setBusy(true)
    setError(null)
    try {
      const patch: Record<string, string> = {
        thinkingSelfHosted: selfHostedThinking ? '1' : '0',
        thinkingExternal: externalThinking ? '1' : '0',
      }
      for (const key of Object.keys(FIELD) as ModelKey[]) patch[FIELD[key]] = models[key]
      await adminApi.updateSettings(patch)
      markDirty(false)
      await onSaved()
      setSaved(true)
    } catch (err) {
      setError(err instanceof ApiError ? refusal(err.detail, t) : t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card className="space-y-4 p-4" data-section="model-roles">
      <div className="flex items-start gap-3">
        <div className="grid size-9 shrink-0 place-items-center rounded-control bg-accent-soft text-accent max-sm:hidden">
          <Cpu size={17} />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-base font-medium">{t('작업별 모델')}</p>
          <p className="text-sm text-muted">
            {t('화면별 기본 모델을 설정합니다. 챗·보고서·슬라이드의 기본값은 Super Agent이며, 사용자가 선택한 모델이 우선 적용됩니다.')}
          </p>
        </div>
      </div>

      <div className="grid gap-4 border-t border-line pt-4 lg:grid-cols-2">
        {SURFACES.map((row) => (
          <ModelSelect
            key={row.key}
            label={t(row.label)}
            value={models[row.key]}
            choices={roles.choices[row.from]}
            superAgent={row.superAgent}
            empty={
              row.empty !== undefined
                ? t(row.empty)
                : row.none !== undefined && roles.choices[row.from].length === 0
                  ? t(row.none)
                  : undefined
            }
            onChange={pick(row.key)}
          />
        ))}
      </div>

      <div className="space-y-3 border-t border-line pt-4">
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-base font-medium">{t('내부 모델 추론 사용')}</p>
            <p className="text-sm text-muted">
              {t('사용자가 직접 선택한 내부 모델에 적용됩니다. 판단이 더 정확해지지만 호출마다 수십 초에서 수 분이 더 걸립니다. Super Agent의 추론 강도는 작업 종류별 표에서 설정합니다.')}
            </p>
          </div>
          <Switch
            checked={selfHostedThinking}
            onChange={(v) => {
              touch()
              setSelfHostedThinking(v)
            }}
            label={t('내부 모델 추론 사용')}
          />
        </div>
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-base font-medium">{t('외부 모델 추론 사용')}</p>
            <p className="text-sm text-muted">
              {t('사용자가 직접 선택한 외부 모델에 적용됩니다. 추론을 끌 수 없는 모델은 꺼도 계속 추론합니다. Super Agent의 추론 강도는 작업 종류별 표에서 설정합니다.')}
            </p>
          </div>
          <Switch
            checked={externalThinking}
            onChange={(v) => {
              touch()
              setExternalThinking(v)
            }}
            label={t('외부 모델 추론 사용')}
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4">
        <p className="min-w-0 flex-1 max-sm:basis-32 text-sm text-muted">
          {t('바로 적용됩니다. 진행 중인 대화에는 다음 메시지부터 적용됩니다.')}
        </p>
        {error && (
          <p className="text-sm text-danger" role="alert">
            {error}
          </p>
        )}
        {saved && !error && <p className="text-sm text-success">{t('저장했습니다')}</p>}
        <Button disabled={busy} onClick={() => void save()}>
          {busy ? t('저장 중…') : t('저장')}
        </Button>
      </div>
    </Card>
  )
}
