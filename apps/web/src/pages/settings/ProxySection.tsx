import { CircleCheck, RefreshCw, Server, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Badge, Button, Card, Field, Input } from '@/components/ui'
import { ApiError, adminApi, errorMessage, modelsApi, type SystemSettings } from '@/lib/api'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { useT } from '@/lib/useT'
import { useUnsavedMark } from '@/lib/unsaved'
import { formatDateTime } from '@/lib/utils'
import type { SettingsFetch } from './SettingsFetch'
import { useStore } from '@/store/useStore'

/** The admin's own LiteLLM address, never the derived or environment one shown as in force. */
function storedBaseUrl(settings: SystemSettings): string {
  if (settings.litellm.baseUrlOverride !== undefined) return settings.litellm.baseUrlOverride
  return settings.litellm.baseUrlSource === 'database' ? settings.litellm.baseUrl : ''
}

/** App key never shown again (blank keeps it); cleared addresses fall back to the environment. */
export function ProxySection({
  settings,
  status,
  reload,
}: {
  settings: SystemSettings | null
  /** Our API's answer: a failed fetch is not 「확인하는 중」 and not 「연결되지 않음」. */
  status: SettingsFetch
  reload: () => Promise<void>
}) {
  const t = useT()
  const phone = useMediaQuery('(max-width: 40rem)')
  const { loadModels } = useStore()
  const [baseUrl, setBaseUrl] = useState('')
  const [kloudllmUrl, setKloudllmUrl] = useState('')
  const [appKey, setAppKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [probe, setProbe] = useState<{ ok: boolean; detail: string } | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  // Typing wins over a late fetch.
  const dirty = useRef(false)
  // Also kept as state: in-app links and tab close ask while set.
  const markUnsaved = useUnsavedMark('system.proxy')
  const markDirty = (on: boolean) => {
    dirty.current = on
    markUnsaved(on)
  }

  // Sent only when edited: saving the derived address back would freeze it as an override.
  const baseUrlEdited = useRef(false)

  useEffect(() => {
    if (!settings || dirty.current) return
    baseUrlEdited.current = false
    setBaseUrl(storedBaseUrl(settings))
    setKloudllmUrl(settings.litellm.kloudllmBaseUrl)
    setAppKey('')
  }, [settings])

  const resetForm = async () => {
    markDirty(false)
    await reload()
  }

  const connected = settings?.status === 'ok'
  // Unreached API, not a LiteLLM verdict: nothing on screen says what LiteLLM is doing.
  const unknown = !settings && !!status.error

  return (
    <div className="space-y-5">
      <Card className="flex flex-wrap items-center gap-3 p-4">
        {/* Null: not fetched yet, not disconnected. */}
        <Server
          size={18}
          className={unknown ? 'text-danger' : !settings ? 'text-muted' : connected ? 'text-success' : 'text-danger'}
        />
        {/* A basis, so a phone wraps the buttons below instead of squeezing this text. */}
        <div className="min-w-0 flex-1 max-sm:basis-32">
          <p className="text-base font-medium" data-testid="proxy-status">
            {unknown
              ? t('설정을 불러오지 못해 LiteLLM 연결 상태를 확인할 수 없습니다')
              : !settings
                ? t('LiteLLM 연결 상태를 확인하는 중입니다')
                : connected
                  ? t('LiteLLM에 연결되어 있습니다')
                  : t('LiteLLM에 연결되지 않았습니다')}
          </p>
          <p className="break-all text-base text-muted max-sm:text-sm">
            {settings ? settings.litellm.baseUrl || t('주소가 설정되지 않았습니다') : ' '}
          </p>
          {status.error && (
            <p className="break-words text-base text-danger" role="alert">
              {settings
                ? t('설정을 새로 불러오지 못했습니다. 마지막으로 불러온 내용을 표시합니다.')
                : null}{' '}
              {status.error}
            </p>
          )}
          {status.checkedAt && (
            <p className="text-sm text-faint" data-testid="proxy-checked-at">
              {t('마지막 확인 {time}').replace('{time}', formatDateTime(status.checkedAt))}
            </p>
          )}
        </div>
        {status.error && (
          <Button disabled={status.loading} onClick={() => void reload()}>
            <RefreshCw size={14} className={status.loading ? 'animate-spin' : undefined} />
            {t('다시 시도')}
          </Button>
        )}
        <Button
          disabled={busy}
          title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined}
          onClick={async () => {
            setBusy(true)
            setProbe(null)
            try {
              const result = await adminApi.testSettings()
              setProbe({
                ok: result.ok,
                detail: result.ok
                  ? t.n('연결됨 · 모델 {n}개', result.models ?? 0)
                  : t(result.detail ?? '연결하지 못했습니다. 잠시 뒤 다시 시도하세요.'),
              })
              await reload()
            } catch (err) {
              setProbe({ ok: false, detail: errorMessage(err, t('연결을 확인하지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
            } finally {
              setBusy(false)
            }
          }}
        >
          {t('연결 테스트')}
        </Button>
        {/* Bypasses the server's 30s catalogue cache. */}
        <Button
          disabled={busy}
          title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined}
          onClick={async () => {
            setBusy(true)
            setRefreshing(true)
            setProbe(null)
            try {
              const { models } = await modelsApi.refresh()
              // Pickers read the catalogue from the store.
              await loadModels()
              setProbe({
                ok: true,
                detail: t.n('모델 목록을 새로 고쳤습니다 · 모델 {n}개', models.length),
              })
            } catch (err) {
              setProbe({
                ok: false,
                detail:
                  err instanceof ApiError ? err.detail : t('모델 목록을 새로 고치지 못했습니다. 잠시 뒤 다시 시도하세요.'),
              })
            } finally {
              setRefreshing(false)
              setBusy(false)
            }
          }}
        >
          <RefreshCw size={14} className={refreshing ? 'animate-spin' : undefined} />
          {phone ? t('목록 새로고침') : t('모델 목록 새로고침')}
        </Button>
      </Card>

      {probe && (
        <p
          className={`flex items-start gap-1.5 rounded-control border px-3 py-2 text-base ${
            probe.ok
              ? 'border-success/25 bg-success/5 text-success'
              : 'border-danger/25 bg-danger/5 text-danger'
          }`}
        >
          {probe.ok ? (
            <CircleCheck size={14} className="mt-0.5 shrink-0" />
          ) : (
            <TriangleAlert size={14} className="mt-0.5 shrink-0" />
          )}
          {probe.detail}
        </p>
      )}

      <Field
        label={t('KloudLLM 게이트웨이 주소')}
        hint={t('모델(/litellm)을 불러오는 주소입니다. 비워 두면 서버에 설정된 기본 주소를 사용합니다.')}
      >
        <Input
          value={kloudllmUrl}
          onChange={(e) => {
            setKloudllmUrl(e.target.value)
            markDirty(true)
          }}
          placeholder={settings?.litellm.kloudllmBaseUrlEffective || 'http://llm-host:8080'}
          aria-label={t('KloudLLM 게이트웨이 주소')}
          className="font-mono text-base"
          spellCheck={false}
        />
      </Field>

      <Field
        label={t('LiteLLM 주소')}
        hint={t('비워 두면 환경 변수 LITELLM_BASE_URL을 사용하고, 그 값도 없으면 KloudLLM 게이트웨이 주소의 /litellm을 사용합니다.')}
      >
        <div className="flex items-center gap-2 max-sm:flex-wrap">
          <Input
            value={baseUrl}
            onChange={(e) => {
              setBaseUrl(e.target.value)
              baseUrlEdited.current = true
              markDirty(true)
            }}
            placeholder={settings?.litellm.baseUrl || 'http://llm-host:8080/litellm'}
            className="font-mono text-base max-sm:basis-full"
          />
          {settings && (
            <Badge>
              {settings.litellm.baseUrlSource === 'database'
                ? t('직접 지정')
                : settings.litellm.baseUrlSource === 'backend'
                  ? t('게이트웨이 주소 사용')
                  : settings.litellm.baseUrlSource === 'environment'
                    ? t('환경 변수 LITELLM_BASE_URL')
                    : t('기본값')}
            </Badge>
          )}
        </div>
      </Field>

      {(settings?.unpricedModels?.length ?? 0) > 0 && (
        <Card className="border-warn/30 bg-warn/5 p-4">
          <p className="flex items-center gap-1.5 text-base font-medium text-warn">
            <TriangleAlert size={14} />
            {t.n('가격 정보가 없어 숨긴 모델 {n}개', settings!.unpricedModels.length)}
          </p>
          <p className="mt-1 text-base text-muted">
            {t('단가 정보가 없어 목록에서 제외된 모델입니다. 사용하려면 KloudLLM 모델 카탈로그에 단가를 등록하세요.')}
          </p>
          <ul className="mt-2 space-y-0.5">
            {settings!.unpricedModels.map((m) => (
              <li key={m.id} className="font-mono text-sm text-faint">
                {m.id} <span className="text-muted">({m.provider})</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <Field
        label={t('KloudLLM 앱 키')}
        hint={t('KloudLLM에서 manage.sh app create --name kloudchat --admin으로 발급한 키를 입력하세요. 마스터 키는 사용하지 마세요. 저장한 키는 표시되지 않으며, 비워 두면 기존 키를 유지합니다.')}
      >
        <div className="flex items-center gap-2 max-sm:flex-wrap">
          <Input
            type="password"
            value={appKey}
            onChange={(e) => {
              setAppKey(e.target.value)
              markDirty(true)
            }}
            placeholder={
              settings?.litellm.appKeySet
                ? t('현재 키 {preview} · 변경하려면 새 키 입력').replace('{preview}', settings.litellm.appKeyPreview)
                : t('설정되지 않음')
            }
            autoComplete="off"
            className="font-mono text-base max-sm:basis-full"
          />
          {settings && (
            <Badge tone={settings.litellm.appKeySet ? 'success' : 'danger'}>
              {settings.litellm.appKeySet
                ? settings.litellm.appKeySource === 'database'
                  ? t('직접 지정')
                  : t('환경 변수')
                : t('없음')}
            </Badge>
          )}
        </div>
      </Field>

      {error && (
        <p className="flex items-start gap-1.5 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-base text-danger">
          <TriangleAlert size={14} className="mt-0.5 shrink-0" />
          {error}
        </p>
      )}

      <div className="flex items-center gap-2">
        <Button
          variant="primary"
          disabled={busy}
          title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined}
          onClick={async () => {
            setBusy(true)
            setError(null)
            setProbe(null)
            try {
              await adminApi.updateSettings({
                // empty: back to the address derived from the gateway
                ...(baseUrlEdited.current ? { baseUrl: baseUrl.trim() } : {}),
                kloudllmBaseUrl: kloudllmUrl.trim(),
                // Omitted, not empty: empty clears the key.
                ...(appKey ? { appKey } : {}),
              })
              await resetForm()
              await loadModels()
            } catch (err) {
              setError(err instanceof ApiError ? err.detail : t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
            } finally {
              setBusy(false)
            }
          }}
        >
          {busy ? t('저장 중…') : t('저장')}
        </Button>
        <Button
          disabled={busy}
          title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined}
          onClick={async () => {
            setBusy(true)
            setError(null)
            setProbe(null)
            try {
              // Empty addresses clear the overrides; key untouched.
              await adminApi.updateSettings({ baseUrl: '', kloudllmBaseUrl: '' })
              await resetForm()
              await loadModels()
            } catch (err) {
              setError(errorMessage(err, t('환경 변수 값으로 되돌리지 못했습니다. 잠시 뒤 다시 시도하세요.')))
            } finally {
              setBusy(false)
            }
          }}
        >
          {t('환경 변수 값으로 되돌리기')}
        </Button>
      </div>

      <p className="text-xs text-faint">
        {t('키는 암호화해 저장하며, 저장한 뒤에는 다시 표시되지 않습니다.')}
      </p>
    </div>
  )
}
