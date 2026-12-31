import { TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, Field, Input, Modal } from '@/components/ui'
import { CopyButton } from '@/components/ui/CopyButton'
import { adminApi, errorMessage, type CreatedUser } from '@/lib/api'
import { useT } from '@/lib/useT'

/** 관리자 › 사용자 › 계정 만들기: a mailed link sets the password, or a temporary one is shown once. */
export function CreateUserDialog({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const t = useT()
  const [form, setForm] = useState({ name: '', email: '', credits: '' })
  const [mail, setMail] = useState<boolean | null>(null)
  const [invite, setInvite] = useState(false)
  const [problem, setProblem] = useState<'name' | 'email' | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [made, setMade] = useState<CreatedUser | null>(null)

  useEffect(() => {
    void adminApi
      .settings()
      .then((s) => {
        setMail(s.smtp.passwordResetEnabled)
        setInvite(s.smtp.passwordResetEnabled)
        setForm((f) => (f.credits ? f : { ...f, credits: String(s.modelRoles?.defaultMonthlyCredits ?? '') }))
      })
      .catch(() => setMail(false))
  }, [])

  const edit = (patch: Partial<typeof form>) => {
    setForm((f) => ({ ...f, ...patch }))
    setProblem(null)
    setError(null)
  }
  const submit = async () => {
    if (busy) return
    if (!form.name.trim()) return setProblem('name')
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim())) return setProblem('email')
    setBusy(true)
    try {
      setMade(await adminApi.createUser({
        name: form.name.trim(),
        email: form.email.trim(),
        monthlyCredits: form.credits.trim() ? Number(form.credits) : undefined,
        invite,
      }))
      onCreated()
    } catch (err) {
      setError(errorMessage(err, t('계정을 만들지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  if (made) {
    return (
      <Modal open onClose={onClose} title={t('계정을 만들었습니다')} description={made.user.email}
        footer={<div className="flex justify-end"><Button variant="primary" onClick={onClose}>{t('완료')}</Button></div>}>
        {made.password ? (
          <div className="space-y-3">
            {invite && (
              <p className="flex items-start gap-1.5 text-base text-warn">
                <TriangleAlert size={14} className="mt-1 shrink-0" />
                {t('메일을 보내지 못해 임시 비밀번호를 만들었습니다.')}
              </p>
            )}
            <div className="flex items-center gap-2 rounded-control border border-line bg-elevated px-3 py-2">
              <code className="min-w-0 flex-1 font-mono text-base break-all" data-testid="temporary-password">{made.password}</code>
              <CopyButton text={made.password} label={t('임시 비밀번호')} />
            </div>
            <p className="text-base text-muted">
              {t('임시 비밀번호는 지금만 볼 수 있습니다. 사용자에게 직접 전달하세요. 처음 로그인하면 새 비밀번호를 정해야 합니다.')}
            </p>
          </div>
        ) : (
          <p className="text-base text-muted">{t('비밀번호를 정하는 링크를 메일로 보냈습니다. 링크는 7일 동안 유효합니다.')}</p>
        )}
      </Modal>
    )
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={t('계정 만들기')}
      description={t('승인 절차 없이 바로 사용할 수 있는 계정을 만듭니다. 가입 가능한 이메일 도메인 제한은 적용되지 않습니다.')}
      footer={
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t('취소')}</Button>
          <Button variant="primary" disabled={busy || mail === null} onClick={() => void submit()}>{t('계정 만들기')}</Button>
        </div>
      }
    >
      <form
        noValidate
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <Field label={t('이름')} required error={problem === 'name' ? t('이름을 입력하세요.') : null}>
          <Input value={form.name} maxLength={80} autoComplete="off" onChange={(e) => edit({ name: e.target.value })} />
        </Field>
        <Field label={t('이메일')} required error={problem === 'email' ? t('올바른 이메일 주소를 입력하세요.') : null}>
          <Input type="email" value={form.email} autoComplete="off" onChange={(e) => edit({ email: e.target.value })} />
        </Field>
        <Field label={t('월 크레딧')}>
          <Input type="number" min={0} max={100_000_000} value={form.credits} onChange={(e) => edit({ credits: e.target.value })} />
        </Field>
        {mail && (
          <fieldset>
            <legend className="mb-1.5 text-base font-medium">{t('비밀번호')}</legend>
            <div className="space-y-2">
              {([
                { on: true, label: '사용자가 직접 정하기', note: '비밀번호를 정하는 링크를 메일로 보냅니다.' },
                { on: false, label: '임시 비밀번호 만들기', note: '관리자가 사용자에게 직접 전달합니다. 처음 로그인하면 바꿔야 합니다.' },
              ] as const).map((o) => (
                <label key={o.label} className="flex cursor-pointer items-start gap-2.5">
                  <input type="radio" name="create-user-password" checked={invite === o.on} onChange={() => setInvite(o.on)}
                    className="mt-1 size-4 shrink-0 accent-[var(--accent)]" />
                  <span>
                    <span className="text-base font-medium">{t(o.label)}</span>
                    <span className="block text-sm text-muted">{t(o.note)}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
        )}
        {mail === false && (
          <p className="text-sm text-muted">{t('임시 비밀번호가 만들어집니다. 메일 서버를 설정하면 비밀번호를 정하는 링크를 메일로 보낼 수 있습니다.')}</p>
        )}
        {error && <p role="alert" className="text-base text-danger">{error}</p>}
      </form>
    </Modal>
  )
}
