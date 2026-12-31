import { TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Badge, Button, Field, Input } from '@/components/ui'
import { CopyButton } from '@/components/ui/CopyButton'
import { adminApi, errorMessage, type SystemSettings } from '@/lib/api'
import { useT } from '@/lib/useT'
import { useUnsavedMark } from '@/lib/unsaved'

const MODES: { value: 'open' | 'approval' | 'closed'; label: string; note: string }[] = [
  {
    value: 'approval',
    label: '승인 후 사용',
    note: '가입하면 승인 대기 상태가 됩니다. 관리자가 승인하면서 월 크레딧을 설정합니다.',
  },
  {
    value: 'open',
    label: '바로 사용',
    note: '가입 즉시 기본 월 크레딧으로 사용합니다.',
  },
  {
    value: 'closed',
    label: '받지 않음',
    note: '가입 신청을 받지 않습니다. 새 계정은 사용자 관리에서 만듭니다.',
  },
]

export function SignupSection({
  settings,
  onSaved,
}: {
  settings: SystemSettings | null
  onSaved: () => Promise<void>
}) {
  const t = useT()
  const [mode, setMode] = useState<'open' | 'approval' | 'closed'>('approval')
  const [domains, setDomains] = useState('')
  const [verify, setVerify] = useState(false)
  const [credits, setCredits] = useState('')
  const [google, setGoogle] = useState({ on: false, id: '', secret: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Typing wins over a late fetch.
  const dirty = useRef(false)
  // Also kept as state: in-app links and tab close ask while set.
  const markUnsaved = useUnsavedMark('system.signup')
  const markDirty = (on: boolean) => {
    dirty.current = on
    markUnsaved(on)
  }

  useEffect(() => {
    if (!settings || dirty.current) return
    setMode(settings.signup.mode)
    setDomains(settings.signup.domains.join(', '))
    setVerify(settings.signup.verifyEmail)
    setGoogle({ on: settings.google.enabled, id: settings.google.clientId, secret: '' })
    setCredits(String(settings.modelRoles?.defaultMonthlyCredits ?? ''))
  }, [settings])

  if (!settings) return null

  const stored = settings.signup
  const changed =
    mode !== stored.mode ||
    domains.trim() !== stored.domains.join(', ') ||
    verify !== stored.verifyEmail ||
    google.on !== settings.google.enabled ||
    google.id.trim() !== settings.google.clientId ||
    google.secret.trim() !== '' ||
    (settings.modelRoles !== undefined &&
      credits.trim() !== String(settings.modelRoles.defaultMonthlyCredits))
  const creditsValid = /^\d{1,10}$/.test(credits.trim()) && Number(credits.trim()) <= 1_000_000_000

  const save = async () => {
    setBusy(true)
    setError(null)
    try {
      await adminApi.updateSettings({
        signupMode: mode,
        signupDomains: domains,
        signupVerifyEmail: verify ? 'on' : '',
        googleEnabled: google.on ? 'on' : '',
        googleClientId: google.id.trim(),
        ...(google.secret.trim() ? { googleClientSecret: google.secret.trim() } : {}),
        ...(settings.modelRoles ? { defaultMonthlyCredits: credits.trim() } : {}),
      })
      markDirty(false)
      await onSaved()
    } catch (err) {
      setError(errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      <Field label={t('가입 방식')}>
        <div className="space-y-2">
          {MODES.map((row) => (
            <label
              key={row.value}
              className="flex cursor-pointer items-start gap-3 rounded-control border border-line px-3 py-2.5 max-sm:flex-wrap"
            >
              <input
                type="radio"
                name="signup-mode"
                checked={mode === row.value}
                onChange={() => {
                  markDirty(true)
                  setMode(row.value)
                }}
                className="mt-1 size-4 accent-[var(--accent)]"
              />
              <span className="min-w-0 flex-1 max-sm:basis-3/4">
                <span className="text-base font-medium">{t(row.label)}</span>
                <span className="ml-2 text-sm text-muted max-sm:mt-0.5 max-sm:ml-0 max-sm:block">{t(row.note)}</span>
              </span>
              {stored.mode === row.value && stored.modeSource === 'environment' && (
                <Badge title={t('SIGNUP_MODE 환경 변수의 값입니다. 여기서 선택한 값이 우선 적용됩니다.')}>
                  {t('환경 변수')}
                </Badge>
              )}
            </label>
          ))}
        </div>
      </Field>

      <Field
        label={t('가입 가능한 이메일 도메인')}
        hint={t(
          '쉼표로 구분하세요. 비워 두면 모든 이메일 주소로 가입할 수 있습니다. 하위 도메인은 따로 입력해야 합니다.',
        )}
      >
        <Input
          value={domains}
          onChange={(e) => {
            markDirty(true)
            setDomains(e.target.value)
          }}
          placeholder="example.ac.kr, example.org"
          className="font-mono text-base"
        />
      </Field>

      <Field label={t('이메일 인증')}>
        <label className="flex cursor-pointer items-start gap-3 rounded-control border border-line px-3 py-2.5">
          <input
            type="checkbox"
            checked={verify}
            onChange={(e) => {
              markDirty(true)
              setVerify(e.target.checked)
            }}
            className="mt-1 size-4 accent-[var(--accent)]"
          />
          <span className="min-w-0 flex-1">
            <span className="text-base font-medium">{t('가입한 이메일로 확인 메일 보내기')}</span>
            <span className="ml-2 text-sm text-muted max-sm:mt-0.5 max-sm:ml-0 max-sm:block">
              {t('메일의 링크를 눌러야 가입이 완료됩니다. 승인 방식에서는 그다음 관리자 승인을 기다립니다.')}
            </span>
          </span>
        </label>
        {verify && !settings.smtp.passwordResetEnabled && (
          <p className="mt-2 flex items-start gap-1.5 text-sm text-warn">
            <TriangleAlert size={14} className="mt-0.5 shrink-0" />
            {t('메일 탭에 발송 서버가 설정되지 않았습니다. 이 설정을 켜도 확인 메일이 발송되지 않으며 인증 없이 가입됩니다.')}
          </p>
        )}
      </Field>

      {/* Not a `Field`: its label would make every line here toggle the box. */}
      <section aria-label={t('Google 로그인')}>
        <p className="mb-1.5 text-base font-medium">{t('Google 로그인')}</p>
        <div className="space-y-3 rounded-control border border-line px-3 py-2.5">
          <label className="flex cursor-pointer items-start gap-3">
            <input
              type="checkbox"
              checked={google.on}
              onChange={(e) => {
                markDirty(true)
                setGoogle({ ...google, on: e.target.checked })
              }}
              className="mt-1 size-4 accent-[var(--accent)]"
            />
            <span className="min-w-0 flex-1">
              <span className="text-base font-medium">{t('Google 계정으로 가입하고 로그인하기')}</span>
              <span className="block text-sm text-muted">
                {t('위에 입력한 도메인의 Google 계정만 가입할 수 있습니다. 가입 방식(승인 후 사용·바로 사용)은 똑같이 적용됩니다.')}
              </span>
            </span>
          </label>
          {google.on && !domains.trim() && (
            <p className="flex items-start gap-1.5 text-sm text-warn">
              <TriangleAlert size={14} className="mt-0.5 shrink-0" />
              {t('Google 로그인을 사용하려면 가입 가능한 이메일 도메인을 입력하세요.')}
            </p>
          )}
          {google.on && (
            <>
              <div>
                <p className="text-sm text-muted">{t('Google Cloud 콘솔에서 웹 애플리케이션용 OAuth 클라이언트를 만들고, 승인된 리디렉션 URI에 아래 주소를 등록하세요.')}</p>
                {settings.google.redirectUri ? (
                  <div className="mt-1 flex items-center gap-2">
                    <code className="min-w-0 flex-1 font-mono text-sm break-all">{settings.google.redirectUri}</code>
                    <CopyButton text={settings.google.redirectUri} label={t('리디렉션 URI')} />
                  </div>
                ) : (
                  <p className="mt-1 flex items-start gap-1.5 text-sm text-warn">
                    <TriangleAlert size={14} className="mt-0.5 shrink-0" />
                    {t('Google 로그인을 사용하려면 메일 탭에서 서비스 주소를 입력하세요.')}
                  </p>
                )}
              </div>
              <Input
                aria-label={t('Google 클라이언트 ID')}
                placeholder={t('클라이언트 ID')}
                value={google.id}
                maxLength={300}
                autoComplete="off"
                onChange={(e) => {
                  markDirty(true)
                  setGoogle({ ...google, id: e.target.value })
                }}
                className="font-mono text-base"
              />
              <Input
                type="password"
                aria-label={t('Google 클라이언트 비밀 키')}
                placeholder={settings.google.secretSet ? t('비밀 키가 저장되어 있습니다. 바꿀 때만 입력하세요.') : t('클라이언트 비밀 키')}
                value={google.secret}
                maxLength={300}
                autoComplete="new-password"
                onChange={(e) => {
                  markDirty(true)
                  setGoogle({ ...google, secret: e.target.value })
                }}
                className="font-mono text-base"
              />
            </>
          )}
        </div>
      </section>

      {settings.modelRoles && (
        <Field
          label={t('새 계정의 월 크레딧')}
          hint={t('새 계정에 매월 지급되는 크레딧(약 {usd}달러)입니다. 가입을 승인할 때 변경할 수 있습니다.').replace(
            '{usd}',
            (Number(credits.trim() || 0) / (settings.credits.perUsd || 1)).toLocaleString(undefined, {
              maximumFractionDigits: 2,
            }),
          )}
        >
          <Input
            type="number"
            min={0}
            max={1_000_000_000}
            step={1000}
            value={credits}
            onChange={(e) => {
              markDirty(true)
              setCredits(e.target.value)
            }}
            className="font-mono text-base"
          />
        </Field>
      )}

      {error && (
        <p className="flex items-start gap-1.5 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-base text-danger">
          <TriangleAlert size={14} className="mt-0.5 shrink-0" />
          {error}
        </p>
      )}

      <div className="flex items-center gap-2">
        <Button
          disabled={busy || !changed || (settings.modelRoles !== undefined && !creditsValid)}
          title={!changed ? t('변경된 내용이 없습니다') : busy ? t('저장 중…') : undefined}
          onClick={() => void save()}
        >
          {t('저장')}
        </Button>
        <span className="text-sm text-muted">
          {t('새로 가입하는 계정부터 적용됩니다.')}
        </span>
      </div>
    </div>
  )
}
