import { useState } from 'react'
import { Button } from '@/components/ui'
import { kindMeta } from '@/lib/kinds'
import { adminApi, errorMessage, type SystemSettings } from '@/lib/api'
import { useServerValue } from '@/lib/useServerValue'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'
import type { SessionKind } from '@/types'
import { useMarkUnsaved } from '@/lib/unsaved'

/** Surfaces that can be switched off; chat cannot. */
const OPTIONAL: SessionKind[] = ['report', 'sheet', 'slides', 'image', 'av']

const NOTE: Partial<Record<SessionKind, string>> = {
  image: '생성할 때마다 크레딧이 차감됩니다.',
  av: '생성할 때마다 크레딧이 차감됩니다. 내부 음성 모델은 무료입니다.',
}

export function FeaturesSection({
  settings,
  onSaved,
}: {
  settings: SystemSettings | null
  onSaved: () => Promise<void>
}) {
  const t = useT()
  const refreshConfig = useStore((s) => s.refreshConfig)
  const [enabled, setEnabled] = useState<SessionKind[]>([])
  const [apiSuper, setApiSuper] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useServerValue(settings ? settings.enabledKinds as SessionKind[] : undefined, setEnabled)
  useServerValue(settings ? settings.apiSuperAgentEnabled ?? true : undefined, setApiSuper)

  const dirty =
    !!settings &&
    (JSON.stringify([...enabled].sort()) !==
      JSON.stringify([...(settings.enabledKinds as SessionKind[])].sort()) ||
      apiSuper !== (settings.apiSuperAgentEnabled ?? true))
  useMarkUnsaved('system.features', dirty)

  if (!settings) return null

  const toggle = (kind: SessionKind) =>
    setEnabled((prev) =>
      prev.includes(kind) ? prev.filter((k) => k !== kind) : [...prev, kind],
    )

  const save = async () => {
    setBusy(true)
    setError(null)
    try {
      await adminApi.updateSettings({
        enabledKinds: OPTIONAL.filter((k) => enabled.includes(k)).join(','),
        apiSuperAgentEnabled: apiSuper ? '1' : '0',
      })
      await onSaved()
      await refreshConfig()
    } catch (err) {
      setError(errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3 rounded-control border border-line bg-panel px-3 py-2.5">
        <span className="text-base font-medium">{t(kindMeta.chat.label)}</span>
        <span className="text-sm text-muted">{t('항상 사용할 수 있습니다.')}</span>
      </div>

      {OPTIONAL.map((kind) => {
        const on = enabled.includes(kind)
        return (
          <label
            key={kind}
            className="flex cursor-pointer items-center gap-3 rounded-control border border-line px-3 py-2.5"
          >
            <input
              type="checkbox"
              checked={on}
              onChange={() => toggle(kind)}
              className="size-4 accent-[var(--accent)]"
            />
            <span className="min-w-0 flex-1">
              <span className="text-base font-medium">{t(kindMeta[kind].label)}</span>
              {NOTE[kind] && (
                <span className="ml-2 text-sm text-muted">{t(NOTE[kind])}</span>
              )}
            </span>
          </label>
        )
      })}

      <label className="flex cursor-pointer items-center gap-3 rounded-control border border-line px-3 py-2.5">
        <input
          type="checkbox"
          checked={apiSuper}
          onChange={() => setApiSuper((on) => !on)}
          className="size-4 accent-[var(--accent)]"
        />
        <span className="text-base font-medium">{t('Super Agent를 API 모델로 제공')}</span>
      </label>

      {error && <p role="alert" className="text-base text-danger">{error}</p>}
      <div className="flex items-center gap-2">
        <Button
          disabled={busy || !dirty}
          title={!dirty ? t('변경된 내용이 없습니다') : busy ? t('저장 중…') : undefined}
          onClick={() => void save()}
        >
          {t('저장')}
        </Button>
        <span className="text-sm text-muted">
          {t('사용하지 않는 기능은 메뉴에서 숨겨지고 새 작업을 만들 수 없습니다. 기존 기록은 유지됩니다.')}
        </span>
      </div>
    </div>
  )
}
