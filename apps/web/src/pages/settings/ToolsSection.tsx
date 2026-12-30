import { CircleCheck, Plug, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Badge, Button, Card, Field, Input } from '@/components/ui'
import { adminApi, errorMessage, type SystemSettings } from '@/lib/api'
import { useMarkUnsaved } from '@/lib/unsaved'
import { followServer, useServerValue } from '@/lib/useServerValue'
import { useT } from '@/lib/useT'

type Feature = SystemSettings['tools']['features'][number]
type ProbeResult = { ok: boolean; detail: string }

const OVERRIDE_KEYS: Record<Feature['key'], string> = {
  search: 'toolsSearchUrl',
  fetch: 'toolsFetchUrl',
  exec: 'toolsExecUrl',
  research: 'toolsResearchUrl',
  index: 'toolsIndexUrl',
  ocr: 'toolsOcrUrl',
}

const SOURCE_LABEL: Record<Feature['source'], string> = {
  database: '직접 지정',
  backend: '도구 게이트웨이 주소 사용',
  environment: '기본값',
}

export function ToolsSection({
  settings,
  onSaved,
}: {
  settings: SystemSettings | null
  onSaved: () => Promise<void>
}) {
  const t = useT()
  const [backendUrl, setBackendUrl] = useState('')
  const [overrides, setOverrides] = useState<Partial<Record<Feature['key'], string>>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [probes, setProbes] = useState<Partial<Record<Feature['key'], ProbeResult>>>({})

  // Derived values left empty: read as inherited, not typed.
  useServerValue(settings?.tools.toolsBaseUrl, setBackendUrl)
  const shownOverrides = useRef<Partial<Record<Feature['key'], string>> | null>(null)
  useEffect(() => {
    if (!settings) return
    const now = Object.fromEntries(settings.tools.features
      .map((f) => [f.key, f.source === 'database' ? f.url : ''])) as Record<Feature['key'], string>
    const before = shownOverrides.current
    shownOverrides.current = now
    // field by field: saving one address keeps the others being typed
    setOverrides((typed) => Object.fromEntries(Object.entries(now).map(([key, url]) => {
      const k = key as Feature['key']
      return [k, before ? followServer(typed[k] ?? '', before[k] ?? '', url) : url]
    })))
  }, [settings])

  useMarkUnsaved(
    'system.tools',
    !!settings &&
      (backendUrl !== settings.tools.toolsBaseUrl ||
        settings.tools.features.some(
          (f) => (overrides[f.key] ?? '') !== (f.source === 'database' ? f.url : ''),
        )),
  )

  if (!settings) return null

  const save = async (patch: Record<string, string>) => {
    setBusy(true)
    setError(null)
    setProbes({})
    try {
      await adminApi.updateSettings(patch)
      await onSaved()
    } catch (err) {
      setError(errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  const testOne = async (key: Feature['key']) => {
    setProbes((p) => ({ ...p, [key]: undefined }))
    const result = await adminApi.testTool(key).catch(() => ({
      ok: false,
      detail: t('확인할 수 없습니다.'),
    }))
    setProbes((p) => ({
      ...p,
      [key]: { ok: result.ok, detail: result.detail ? t(result.detail) : (result.ok ? t('연결됨') : t('실패')) },
    }))
  }

  const testAll = async () => {
    setBusy(true)
    try {
      await Promise.all(settings.tools.features.map((f) => testOne(f.key)))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <Plug size={18} className="text-muted" />
        <div className="min-w-0 flex-1 max-sm:basis-32">
          <p className="text-base font-medium">{t('도구 게이트웨이')}</p>
          <p className="text-base text-muted">
            {t('아래 기능을 한 번에 연결하는 게이트웨이 주소입니다(docker-compose.tools.yml).')}
          </p>
        </div>
      </Card>

      <Field
        label={t('서버 주소')}
        hint={t('기능마다 서버가 다르면 비워 두고 아래에서 각각 지정하세요.')}
      >
        <div className="flex items-center gap-2">
          <Input
            value={backendUrl}
            onChange={(e) => setBackendUrl(e.target.value)}
            placeholder="http://tools-gateway:8080"
            aria-label={t('도구 백엔드 주소')}
            spellCheck={false}
          />
          <Button
            disabled={busy}
            title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined}
            onClick={() => save({ toolsBaseUrl: backendUrl.trim() })}
          >
            {t('저장')}
          </Button>
        </div>
      </Field>

      <div className="flex items-center justify-between">
        <p className="text-base font-medium">{t('기능별 주소')}</p>
        <Button variant="ghost" disabled={busy}
            title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined} onClick={testAll}>
          {t('전체 연결 테스트')}
        </Button>
      </div>

      <div className="space-y-3">
        {settings.tools.features.map((feature) => {
          const probe = probes[feature.key]
          const inherited = feature.source !== 'database'
          return (
            <div key={feature.key} className="rounded-control border border-line p-3">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <span className="text-base font-medium whitespace-nowrap">{t(feature.label)}</span>
                <Badge>{t(SOURCE_LABEL[feature.source])}</Badge>
                {probe && (
                  <span
                    className={`ml-auto flex items-center gap-1 text-sm ${
                      probe.ok ? 'text-success' : 'text-danger'
                    }`}
                  >
                    {probe.ok ? <CircleCheck size={13} /> : <TriangleAlert size={13} />}
                    {probe.detail}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 max-sm:flex-wrap max-sm:justify-end">
                <Input
                  className="max-sm:basis-full"
                  value={overrides[feature.key] ?? ''}
                  onChange={(e) =>
                    setOverrides((o) => ({ ...o, [feature.key]: e.target.value }))
                  }
                  placeholder={inherited ? feature.url : t('주소를 입력하세요')}
                  aria-label={t('{name} 주소').replace('{name}', t(feature.label))}
                  spellCheck={false}
                />
                <Button
                  variant="ghost"
                  disabled={busy}
            title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined}
                  onClick={() =>
                    save({ [OVERRIDE_KEYS[feature.key]]: (overrides[feature.key] ?? '').trim() })
                  }
                >
                  {t('저장')}
                </Button>
                <Button variant="ghost" disabled={busy}
            title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined} onClick={() => testOne(feature.key)}>
                  {t('테스트')}
                </Button>
              </div>
            </div>
          )
        })}
      </div>

      {error && <p role="alert" className="text-base text-danger">{error}</p>}
      <p className="text-sm text-muted">
        {t('비워 둔 항목에는 위 서버 주소를 사용합니다.')}
      </p>
    </div>
  )
}
