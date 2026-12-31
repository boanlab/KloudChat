import { ArrowRight, CircleCheck, Clock, Loader2, Megaphone, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { AgreementBoxes } from '@/components/auth/AgreementBoxes'
import { LegalLinks } from '@/components/auth/LegalLinks'
import { PasswordRule } from '@/components/auth/PasswordRule'
import { Button, ButtonLink, Field, Input, RequiredNote } from '@/components/ui'
import { GoogleMark } from '@/components/auth/GoogleMark'
import { Brand } from '@/components/layout/Brand'
import { ThemeToggle } from '@/components/layout/ThemeToggle'
import { Markdown } from '@/components/chat/Markdown'
import { announcementIn, type AnnouncementText } from '@/lib/announcements'
import { applyBrand } from '@/lib/brand'
import { ApiError, authConfig, isSentence } from '@/lib/api'
import { checkRequired, DEFAULT_PASSWORD_MIN, passwordProblem } from '@/lib/formCheck'
import { missesAgreement, type Agreed, type LegalLink } from '@/lib/legal'
import { kindMeta, kindOrder } from '@/lib/kinds'
import type { SessionKind } from '@/types'
import { useStore } from '@/store/useStore'
import { useT } from '@/lib/useT'
import { PasswordInput } from '@/components/ui/PasswordInput'
import { usePageTitle } from '@/lib/pageTitle'

type FieldKey = 'name' | 'email' | 'password'

const ERRORS: Record<string, string> = {
  invalid_credentials: '이메일 또는 비밀번호가 올바르지 않습니다.',
  invalid_reset_token: '재설정 링크가 올바르지 않습니다. 다시 요청하세요.',
  reset_token_used: '이미 사용한 링크입니다. 새 비밀번호로 로그인하거나 링크를 다시 요청하세요.',
  reset_token_expired: '링크가 만료되었습니다. 다시 요청하세요.',
  email_unavailable: '이미 사용 중인 이메일입니다.',
  account_suspended: '정지된 계정입니다. 관리자에게 문의하세요.',
  account_locked: '로그인에 여러 번 실패해 잠시 잠겼습니다. 잠시 뒤 다시 시도하세요.',
  too_many_requests: '요청이 너무 많습니다. 잠시 뒤 다시 시도하세요.',
  signup_closed: '현재 가입할 수 없습니다. 관리자에게 문의하세요.',
  signup_domain_not_allowed: '이 이메일 도메인으로는 가입할 수 없습니다. 허용된 이메일 주소를 사용하세요.',
  invalid_verify_token: '확인 링크가 올바르지 않습니다. 로그인한 뒤 확인 이메일을 다시 받으세요.',
  verify_token_used: '이미 확인한 링크입니다. 로그인하세요.',
  verify_token_expired: '확인 링크가 만료되었습니다. 로그인한 뒤 확인 이메일을 다시 받으세요.',
  agreement_required: '약관을 확인하고 동의해야 가입할 수 있습니다.',
  network_error: '서버에 연결하지 못했습니다. 잠시 뒤 다시 시도하세요.',
}

/** `?google=` outcomes; anything else gets the general line. */
const GOOGLE_ERRORS: Record<string, string> = {
  cancelled: 'Google 로그인을 취소했습니다.',
  expired: 'Google 로그인 시간이 지났습니다. 다시 시도하세요.',
  domain: '이 Google 계정의 이메일 도메인으로는 가입할 수 없습니다. 허용된 도메인의 계정을 사용하세요.',
  unverified: '기관에서 관리하는 Google 계정이 아닙니다. 기관에서 발급한 Google 계정을 사용하세요.',
  closed: '현재 가입할 수 없습니다. 관리자에게 문의하세요.',
  suspended: '정지된 계정입니다. 관리자에게 문의하세요.',
  other_account: '이 이메일의 계정에는 다른 Google 계정이 연결되어 있습니다. 관리자에게 문의하세요.',
  off: '지금은 Google로 로그인할 수 없습니다. 이메일과 비밀번호로 로그인하세요.',
}
const GOOGLE_FAILED = 'Google로 로그인하지 못했습니다. 잠시 뒤 다시 시도하세요.'

const UNKNOWN_ERROR = '요청을 처리하지 못했습니다. 잠시 뒤 다시 시도하세요.'

export function LoginPage() {
  const t = useT()
  const lang = useStore((s) => s.lang)
  const { login, signup, authError, authRetryAfter, bootstrap, signedOutReason, adoptSession } = useStore()
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  usePageTitle(mode === 'signup' ? t('가입하기') : t('로그인'))
  // No router while signed out: `?token=` on `/verify` confirms signup, elsewhere resets a password.
  const [resetToken, setResetToken] = useState(() =>
    window.location.pathname === '/verify'
      ? null
      : new URLSearchParams(window.location.search).get('token'),
  )
  const [verifying, setVerifying] = useState(() =>
    window.location.pathname === '/verify'
      ? new URLSearchParams(window.location.search).get('token')
      : null,
  )
  const [verified, setVerified] = useState<'active' | 'pending' | null>(null)
  const [signupPolicy, setSignupPolicy] = useState<{
    mode: 'open' | 'approval' | 'closed'
    domains: string[]
    emailVerification: boolean
    available?: boolean
  } | null>(null)
  const signupOpen = signupPolicy ? signupPolicy.available ?? signupPolicy.mode !== 'closed' : true
  useEffect(() => {
    if (!signupOpen) setMode('login')
  }, [signupOpen])
  const [passwordMin, setPasswordMin] = useState(DEFAULT_PASSWORD_MIN)
  const [lockout, setLockout] = useState({ maxFailures: 5, lockoutMinutes: 15 })
  /** Consecutive wrong passwords for this address: warn before the lock. */
  const [failures, setFailures] = useState(0)
  const [fieldError, setFieldError] = useState<{ key: FieldKey; message: string } | null>(null)
  const nameRef = useRef<HTMLInputElement>(null)
  const emailRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const [forgotOpen, setForgotOpen] = useState(false)
  const [sent, setSent] = useState(false)
  const [resetDone, setResetDone] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)
  // Null until the public config answers: no render on a guess.
  const [resetEnabled, setResetEnabled] = useState<boolean | null>(null)
  const [enabledKinds, setEnabledKinds] = useState<SessionKind[] | null>(null)
  const googleOutcome = useStore((s) => s.googleOutcome)
  const [google, setGoogle] = useState(false)
  const [posted, setPosted] = useState<AnnouncementText[]>([])
  const [legal, setLegal] = useState<LegalLink[]>([])
  const [agreed, setAgreed] = useState<Agreed>({})
  const [agreeError, setAgreeError] = useState(false)
  const agreeRef = useRef<HTMLFieldSetElement>(null)
  const toAgree = legal.filter((d) => d.agree)
  const [brand, setBrand] = useState({ name: 'KloudChat', logo: '' })

  useEffect(() => {
    void authConfig
      .get()
      .then((c) => {
        setResetEnabled(c.passwordResetEnabled)
        setLegal(c.legal ?? [])
        setPosted(c.announcements ?? [])
        setGoogle(c.googleSignIn === true)
        if (c.signup) setSignupPolicy(c.signup)
        if (c.password?.minLength) setPasswordMin(c.password.minLength)
        if (c.login) setLockout(c.login)
        // Sidebar order.
        setEnabledKinds(kindOrder.filter((kind) => c.enabledKinds.includes(kind)))
        if (c.brand) {
          setBrand(c.brand)
          applyBrand(c.brand)
        }
      })
      .catch(() => setResetEnabled(false))
  }, [])
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!verifying) return
    const token = verifying
    void authConfig
      .verifyEmail(token)
      .then(({ status, session }) => {
        // Token spent: dropped from the address bar.
        window.history.replaceState(null, '', '/')
        setVerifying(null)
        if (session) adoptSession(session)
        else setVerified(status === 'active' ? 'active' : 'pending')
      })
      .catch((err) => {
        window.history.replaceState(null, '', '/')
        setVerifying(null)
        const code = err instanceof ApiError ? err.detail : ''
        setLocalError(ERRORS[code] ?? t('이메일 주소를 확인하지 못했습니다. 로그인한 뒤 확인 메일을 다시 받으세요.'))
      })
    // Once: a rerun would spend the token twice.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const submitReset = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy || !resetToken) return
    const problem = passwordProblem(t, password, passwordMin)
    setFieldError(problem ? { key: 'password', message: problem } : null)
    if (problem) {
      passwordRef.current?.focus()
      return
    }
    setBusy(true)
    setLocalError(null)
    try {
      await authConfig.resetPassword(resetToken, password)
      window.history.replaceState(null, '', window.location.pathname)
      setResetToken(null)
      setResetDone(true)
      await bootstrap()
    } catch (err) {
      const code = err instanceof ApiError ? err.detail : ''
      setLocalError(ERRORS[code] ?? t('비밀번호를 변경하지 못했습니다. 링크를 다시 요청하세요.'))
    } finally {
      setBusy(false)
    }
  }

  const submitForgot = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    const missing = checkRequired(lang, [{ key: 'email' as const, label: t('이메일'), value: email, control: emailRef }])
    setFieldError(missing)
    if (missing) return
    setBusy(true)
    try {
      await authConfig.forgotPassword(email)
      // Same outcome either way: no disclosure of registration.
      setSent(true)
    } catch (err) {
      const code = err instanceof ApiError ? err.detail : 'network_error'
      setLocalError(ERRORS[code] ?? UNKNOWN_ERROR)
    } finally {
      setBusy(false)
    }
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    const missing = checkRequired<FieldKey>(lang, [
      ...(mode === 'signup' ? [{ key: 'name' as const, label: t('이름'), value: name, control: nameRef }] : []),
      { key: 'email', label: t('이메일'), value: email, control: emailRef },
      { key: 'password', label: t('비밀번호'), value: password, control: passwordRef },
    ])
    const short = mode === 'signup' && !missing ? passwordProblem(t, password, passwordMin) : null
    setFieldError(missing ?? (short ? { key: 'password', message: short } : null))
    if (missing) return
    if (short) {
      passwordRef.current?.focus()
      return
    }
    if (mode === 'signup' && missesAgreement(toAgree, agreed)) {
      setAgreeError(true)
      agreeRef.current?.querySelector<HTMLInputElement>('input:not(:checked)')?.focus()
      return
    }
    setBusy(true)
    try {
      if (mode === 'login') await login(email, password)
      else await signup(email, password, name, agreed)
      setFailures(0)
    } catch (err) {
      // Reason in `authError`; wrong password cleared.
      if (err instanceof ApiError && err.detail === 'invalid_credentials') {
        setFailures((n) => n + 1)
        setPassword('')
        passwordRef.current?.focus()
      }
      // A document was published while the form was open.
      if (err instanceof ApiError && err.detail === 'agreement_required') {
        await authConfig.get().then((c) => setLegal(c.legal ?? [])).catch(() => undefined)
      }
    } finally {
      setBusy(false)
    }
  }

  /** Known code, the server's sentence, or a general one. */
  const lockedMinutes = authError === 'account_locked' && authRetryAfter ? Math.max(1, Math.ceil(authRetryAfter / 60)) : null
  const authText = lockedMinutes
    ? t('로그인에 여러 번 실패해 잠시 잠겼습니다. {n}분 뒤에 다시 시도하세요.').replace('{n}', String(lockedMinutes))
    : authError
    ? ERRORS[authError]
      ? t(ERRORS[authError])
      : isSentence(authError) && !authError.startsWith('http_')
        ? authError
        : t(UNKNOWN_ERROR)
    : null
  const left = lockout.maxFailures - failures
  const lockWarning =
    mode === 'login' && authError === 'invalid_credentials' && failures >= 2 && left > 0
      ? t('{n}번 더 잘못 입력하면 {m}분 동안 로그인이 잠깁니다.')
          .replace('{n}', String(left))
          .replace('{m}', String(lockout.lockoutMinutes))
      : null
  const errorFor = (key: FieldKey) => (fieldError?.key === key ? fieldError.message : null)

  return (
    <div className="flex h-full bg-bg text-fg">
      <div className="relative hidden flex-1 flex-col justify-between overflow-hidden border-r border-line bg-sidebar p-10 lg:flex">
        <div
          className="pointer-events-none absolute -top-32 -left-24 size-[420px] rounded-full opacity-25 blur-3xl"
          style={{ background: 'var(--accent)' }}
        />
        <div className="relative">
          <Brand name={brand.name} logo={brand.logo} size="md" />
        </div>

        <div className="relative max-w-md">
          <h1 className="text-3xl leading-tight font-semibold tracking-tight">
            {t('대화에서 끝나지 않는')}
            <br />
            {t('생성형 AI 워크스페이스')}
          </h1>
          <p className="mt-3 text-base leading-relaxed text-muted">
            {t('프로젝트에 자료와 지침을 모아 대화, 보고서, 슬라이드에 활용하세요.')}
          </p>
          <ul className="mt-8 space-y-3">
            {(enabledKinds ?? []).map((kind) => {
              const meta = kindMeta[kind]
              const Icon = meta.icon
              return (
                <li key={kind} className="flex items-start gap-3">
                  <span
                    className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-control text-white"
                    style={{ background: meta.color }}
                  >
                    <Icon size={13} />
                  </span>
                  <span>
                    <span className="text-base font-medium">{t(meta.label)}</span>
                    <span className="ml-2 text-base text-muted">{t(meta.tagline)}</span>
                  </span>
                </li>
              )
            })}
          </ul>
        </div>

        <p className="relative text-xs text-faint">Apache-2.0</p>
      </div>

      {/* `m-auto`, not `items-center`: a form taller than the screen scrolls from its top. */}
      <div className="relative flex min-w-0 flex-1 overflow-y-auto p-6">
        <ThemeToggle className="absolute top-5 right-5" />

        <div className="m-auto w-full max-w-sm">
          <div className="mb-7 lg:hidden">
            <Brand name={brand.name} logo={brand.logo} size="md" />
          </div>
          {posted.length > 0 && (
            <section aria-label={t('공지사항')} className="mb-6 space-y-2">
              {posted.map((row) => {
                const { title, body } = announcementIn(lang, row)
                return (
                  <div key={row.id} className="rounded-control border border-accent/25 bg-accent-soft px-3 py-2.5">
                    <p className="flex items-start gap-2 text-base font-medium">
                      <Megaphone size={15} className="mt-1 shrink-0 text-accent" aria-hidden />
                      {title}
                    </p>
                    {body && <Markdown className="mt-1 pl-[23px] text-sm">{body}</Markdown>}
                  </div>
                )
              })}
            </section>
          )}
          <h2 className="text-xl font-semibold tracking-tight">
            {resetToken ? t('새 비밀번호 설정') : forgotOpen ? t('비밀번호 재설정') : mode === 'login' ? t('로그인') : t('계정 만들기')}
          </h2>
          <p className="mt-1 text-base text-muted">
            {resetToken
              ? t('새 비밀번호를 설정하면 바로 로그인됩니다. 다른 기기에서는 모두 로그아웃됩니다.')
              : forgotOpen
                ? t('가입한 이메일 주소로 재설정 링크를 보내 드립니다.')
                : mode === 'login'
                  ? t('로그인하고 하던 작업을 이어가세요.')
                  : signupPolicy?.emailVerification
                    ? t('가입하면 확인 메일을 보내 드립니다. 메일의 링크를 누르면 가입이 완료됩니다.')
                    : signupPolicy?.mode === 'open'
                      ? t('가입하면 바로 시작할 수 있습니다.')
                      : t('관리자가 승인하면 사용할 수 있습니다.')}
          </p>

          {verifying && (
            <div className="mt-6 flex items-center gap-2 rounded-control border border-line bg-elevated px-3 py-2.5 text-base text-muted">
              <Loader2 size={14} className="animate-spin" />
              <span>{t('이메일 주소를 확인하는 중…')}</span>
            </div>
          )}
          {verified && (
            <div className="mt-6 flex items-start gap-2 rounded-control border border-success/25 bg-success/5 px-3 py-2.5 text-base text-success">
              <CircleCheck size={14} className="mt-0.5 shrink-0" />
              <span>
                {verified === 'active'
                  ? t('이메일 주소를 확인했습니다. 로그인하세요.')
                  : t('이메일 주소를 확인했습니다. 관리자가 승인하면 사용할 수 있습니다. 로그인하면 승인 상태를 확인할 수 있습니다.')}
              </span>
            </div>
          )}
          {localError && !resetToken && !forgotOpen && (
            <div role="alert" className="mt-6 flex items-start gap-2 rounded-control border border-danger/25 bg-danger/5 px-3 py-2.5 text-base text-danger">
              <TriangleAlert size={14} className="mt-0.5 shrink-0" />
              <span>{localError}</span>
            </div>
          )}

          {signedOutReason === 'expired' && !resetToken && !forgotOpen && (
            <div role="status" className="mt-5 flex items-start gap-2 rounded-control border border-line bg-elevated px-3 py-2.5 text-base text-muted">
              <Clock size={14} className="mt-0.5 shrink-0" />
              <span>{t('로그인이 만료되었습니다. 다시 로그인하면 이전 화면으로 돌아갑니다.')}</span>
            </div>
          )}

          {signedOutReason === 'idle' && !resetToken && !forgotOpen && (
            <div className="mt-5 flex items-start gap-2 rounded-control border border-line bg-elevated px-3 py-2.5 text-base text-muted">
              <Clock size={14} className="mt-0.5 shrink-0" />
              <span>{t('한동안 사용하지 않아 자동으로 로그아웃되었습니다. 다시 로그인하세요.')}</span>
            </div>
          )}

          {resetToken && (
            <form className="mt-6 space-y-4" onSubmit={submitReset}>
              <Field
                label={t('새 비밀번호')}
                required
                error={errorFor('password')}
                hint={<PasswordRule value={password} minLength={passwordMin} />}
              >
                <PasswordInput
                  ref={passwordRef}
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value)
                    setFieldError(null)
                  }}
                  autoComplete="new-password"
                  autoFocus
                />
              </Field>
              {localError && (
                <div role="alert" className="flex items-start gap-2 rounded-control border border-danger/30 bg-danger/5 px-3 py-2.5 text-base text-danger">
                  <TriangleAlert size={14} className="mt-0.5 shrink-0" />
                  <span>{localError}</span>
                </div>
              )}
              <Button
                type="submit"
                variant="primary"
                size="lg"
                className="w-full"
                aria-busy={busy || undefined}
              >
                {busy ? <Loader2 size={16} className="animate-spin" /> : t('비밀번호 변경')}
              </Button>
            </form>
          )}

          {!resetToken && forgotOpen && (
            <div className="mt-6">
              {sent ? (
                <>
                  {/* No disclosure of whether the address has an account. */}
                  <div className="flex items-start gap-2 rounded-control border border-success/25 bg-success/5 px-3 py-2.5 text-base text-success">
                    <CircleCheck size={14} className="mt-0.5 shrink-0" />
                    <span>
                      {t('입력한 주소로 가입된 계정이 있으면 재설정 링크를 보내 드립니다. 링크는 30분 동안 유효합니다.')}
                    </span>
                  </div>
                  <Button
                    className="mt-4 w-full"
                    onClick={() => {
                      setForgotOpen(false)
                      setSent(false)
                    }}
                  >
                    {t('로그인으로 돌아가기')}
                  </Button>
                </>
              ) : (
                <form className="space-y-4" onSubmit={submitForgot}>
                  <Field label={t('이메일')} required error={errorFor('email')}>
                    <Input
                      ref={emailRef}
                      type="email"
                      value={email}
                      onChange={(e) => {
                        setEmail(e.target.value)
                        setFieldError(null)
                      }}
                      placeholder="you@example.com"
                      autoComplete="username"
                      autoFocus
                    />
                  </Field>
                  <Button
                    type="submit"
                    variant="primary"
                    size="lg"
                    className="w-full"
                    aria-busy={busy || undefined}
                  >
                    {busy ? <Loader2 size={16} className="animate-spin" /> : t('재설정 링크 받기')}
                  </Button>
                  <Button className="w-full" onClick={() => setForgotOpen(false)}>
                    {t('취소')}
                  </Button>
                </form>
              )}
            </div>
          )}

          {/* Reset succeeded but the session cookie did not take. */}
          {resetDone && (
            <div className="mt-6 flex items-start gap-2 rounded-control border border-success/25 bg-success/5 px-3 py-2.5 text-base text-success">
              <CircleCheck size={14} className="mt-0.5 shrink-0" />
              <span>{t('비밀번호를 변경했습니다. 새 비밀번호로 로그인하세요.')}</span>
            </div>
          )}

          {googleOutcome === 'link' && !resetToken && !forgotOpen && (
            <div role="status" className="mt-5 flex items-start gap-2 rounded-control border border-line bg-elevated px-3 py-2.5 text-base text-muted">
              <CircleCheck size={14} className="mt-1 shrink-0" />
              <span>{t('이 이메일로 만든 계정이 이미 있습니다. 비밀번호로 한 번 로그인하면 Google 계정이 연결되고, 다음부터는 Google로 바로 로그인할 수 있습니다.')}</span>
            </div>
          )}
          {googleOutcome && googleOutcome !== 'link' && !resetToken && !forgotOpen && (
            <div role="alert" className="mt-5 flex items-start gap-2 rounded-control border border-danger/25 bg-danger/5 px-3 py-2.5 text-base text-danger">
              <TriangleAlert size={14} className="mt-1 shrink-0" />
              <span>{t(GOOGLE_ERRORS[googleOutcome] ?? GOOGLE_FAILED)}</span>
            </div>
          )}

          {!resetToken && !forgotOpen && signupOpen && (
          <div className="mt-6 flex gap-1 rounded-control border border-line bg-elevated p-1">
            {(
              [
                { id: 'login', label: t('로그인') },
                { id: 'signup', label: t('가입하기') },
              ] as const
            ).map((t) => (
              <button
                key={t.id}
                type="button"
                aria-pressed={mode === t.id}
                onClick={() => {
                  setMode(t.id)
                  setFieldError(null)
                  // The other tab's error does not follow the user here.
                  useStore.setState({ authError: null })
                }}
                className={`flex-1 rounded-control px-3 py-1.5 text-base font-medium transition-colors ${
                  mode === t.id ? 'bg-panel text-fg shadow-raised' : 'text-muted hover:text-fg'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>
          )}

          {!resetToken && !forgotOpen && (
          <form className="mt-5 space-y-4" onSubmit={submit} noValidate>
            {mode === 'signup' && <RequiredNote />}
            {mode === 'signup' && (
              <Field label={t('이름')} required error={errorFor('name')}>
                <Input
                  ref={nameRef}
                  value={name}
                  onChange={(e) => {
                    setName(e.target.value)
                    if (fieldError?.key === 'name') setFieldError(null)
                  }}
                  placeholder={t('홍길동')}
                  autoComplete="name"
                />
              </Field>
            )}
            <Field
              label={t('이메일')}
              required={mode === 'signup'}
              error={errorFor('email')}
              hint={
                mode === 'signup' && signupPolicy && signupPolicy.domains.length > 0
                  ? `${t('가입 가능한 이메일 주소')}: ${signupPolicy.domains.map((d) => `@${d}`).join(', ')}`
                  : undefined
              }
            >
              <Input
                ref={emailRef}
                type="email"
                aria-required
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value)
                  setFailures(0)
                  if (fieldError?.key === 'email') setFieldError(null)
                }}
                placeholder={
                  mode === 'signup' && signupPolicy?.domains[0]
                    ? `you@${signupPolicy.domains[0]}`
                    : 'you@example.com'
                }
                autoComplete="username"
              />
            </Field>
            <Field
              label={t('비밀번호')}
              required={mode === 'signup'}
              error={errorFor('password')}
              hint={mode === 'signup' ? <PasswordRule value={password} minLength={passwordMin} /> : undefined}
            >
              <PasswordInput
                ref={passwordRef}
                aria-required
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value)
                  if (fieldError?.key === 'password') setFieldError(null)
                }}
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              />
            </Field>

            {/* Only with mail configured. */}
            {mode === 'login' &&
              (resetEnabled ? (
                <div className="flex justify-end">
                  <button
                    type="button"
                    className="text-sm text-muted hover:text-fg"
                    onClick={() => {
                      setForgotOpen(true)
                      setSent(false)
                    }}
                  >
                    {t('비밀번호를 잊으셨나요?')}
                  </button>
                </div>
              ) : (
                resetEnabled === false && (
                  <p className="text-right text-sm text-faint">
                    {t('비밀번호를 잊은 경우 관리자에게 문의하세요.')}
                  </p>
                )
              ))}

            {mode === 'signup' && toAgree.length > 0 && (
              <AgreementBoxes
                ref={agreeRef}
                items={toAgree}
                agreed={agreed}
                onChange={(next) => {
                  setAgreed(next)
                  setAgreeError(false)
                }}
                error={agreeError ? t('약관을 확인하고 동의해야 가입할 수 있습니다.') : null}
              />
            )}

            {authText && (
              <div role="alert" className="flex items-start gap-2 rounded-control border border-danger/30 bg-danger/5 px-3 py-2.5 text-base text-danger">
                <TriangleAlert size={14} className="mt-0.5 shrink-0" />
                <span>
                  {authText}
                  {lockWarning && <span className="block">{lockWarning}</span>}
                </span>
              </div>
            )}

            <Button
              type="submit"
              variant="primary"
              size="lg"
              className="w-full"
              aria-busy={busy || undefined}
            >
              {busy ? (
                <Loader2 size={16} className="animate-spin" />
              ) : (
                <>
                  {mode === 'login' ? t('로그인') : signupPolicy?.mode === 'open' ? t('가입하기') : t('가입 요청')}
                  <ArrowRight size={16} />
                </>
              )}
            </Button>
          </form>
          )}
          {google && !resetToken && !forgotOpen && (
            <>
              <div className="my-4 flex items-center gap-3 text-sm text-faint" aria-hidden>
                <span className="h-px flex-1 bg-line" />
                {t('또는')}
                <span className="h-px flex-1 bg-line" />
              </div>
              <ButtonLink
                size="lg"
                className="w-full"
                href={`/api/auth/google/start?next=${encodeURIComponent(window.location.pathname + window.location.search)}`}
              >
                <GoogleMark />
                {t('Google로 계속하기')}
              </ButtonLink>
            </>
          )}
          <LegalLinks items={legal} className="mt-6 justify-center" />
        </div>
      </div>
    </div>
  )
}
