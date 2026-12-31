import { Ban, Clock, LogOut, Mail, MailCheck, RefreshCw, Send } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, Card } from '@/components/ui'
import { ApiError, authConfig } from '@/lib/api'
import { formatDate } from '@/lib/utils'
import { LegalLinks } from '@/components/auth/LegalLinks'
import type { LegalLink } from '@/lib/legal'
import { ThemeToggle } from '@/components/layout/ThemeToggle'
import { useStore } from '@/store/useStore'
import { useT } from '@/lib/useT'

/** Non-`active` accounts: unverified, pending, suspended. */
export function PendingApprovalPage() {
  const t = useT()
  const { user, logout, refreshMe } = useStore()
  const suspended = user?.status === 'suspended'
  // Verification lands in another tab; the poll advances this one.
  const unverified = !suspended && user?.emailVerifiedAt === null
  // Configured contact, else the first administrator.
  const [contact, setContact] = useState<string>('')
  const [legal, setLegal] = useState<LegalLink[]>([])
  useEffect(() => {
    void authConfig
      .get()
      .then((c) => {
        setContact(c.contactEmail ?? '')
        setLegal(c.legal ?? [])
      })
      .catch(() => undefined)
  }, [])
  const [resent, setResent] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const resend = async () => {
    setSending(true)
    setResent(null)
    try {
      await authConfig.resendVerification()
      setResent(t('확인 메일을 다시 보냈습니다. 메일함을 확인하세요.'))
    } catch (err) {
      const code = err instanceof ApiError ? err.detail : ''
      setResent(
        code === 'verify_resend_too_soon'
          ? t('방금 메일을 보냈습니다. 1분 뒤 다시 시도하세요.')
          : code === 'mail_not_configured'
            ? t('메일 발송이 설정되지 않았습니다. 관리자에게 문의하세요.')
            : t('보내지 못했습니다. 잠시 뒤 다시 시도하세요.'),
      )
    } finally {
      setSending(false)
    }
  }

  // Until approved or verified; suspension is terminal.
  useEffect(() => {
    if (suspended) return
    const timer = setInterval(() => void refreshMe(), 15_000)
    return () => clearInterval(timer)
  }, [suspended, refreshMe])

  return (
    <div className="relative flex h-full items-center justify-center bg-bg p-6 text-fg">
      <ThemeToggle className="absolute top-5 right-5" />

      <div className="w-full max-w-md text-center">
        <div
          className={`mx-auto mb-5 grid size-12 place-items-center rounded-panel ${
            suspended ? 'bg-danger/10 text-danger' : 'bg-warn/10 text-warn'
          }`}
        >
          {suspended ? <Ban size={22} /> : unverified ? <MailCheck size={22} /> : <Clock size={22} />}
        </div>

        <h1 className="text-xl font-semibold tracking-tight">
          {suspended
            ? t('계정이 정지되었습니다')
            : unverified
              ? t('메일의 링크를 눌러 이메일 주소를 확인하세요')
              : t('승인 대기 중입니다')}
        </h1>
        <p className="mt-2 text-base leading-relaxed text-muted">
          {suspended
            ? t('관리자가 이 계정의 접근을 중지했습니다. 자세한 내용은 관리자에게 문의하세요.')
            : unverified
              ? t('확인 메일의 링크를 누르면 가입이 완료됩니다. 메일이 보이지 않으면 스팸함을 확인하거나 메일을 다시 보내세요.')
              : t('관리자가 승인하면 바로 사용할 수 있습니다. 메일 발송이 설정된 환경에서는 메일로도 알려 드립니다.')}
        </p>

        <Card className="mt-6 space-y-2.5 p-4 text-left">
          {[
            [t('이름'), user?.name],
            [t('이메일'), user?.email],
            [t('요청일'), user && formatDate(user.createdAt)],
            [t('상태'), suspended ? t('정지됨') : unverified ? t('이메일 확인 대기') : t('승인 대기')],
          ].map(([k, v]) => (
            <div key={k} className="flex gap-3 text-base">
              <span className="w-16 shrink-0 text-faint">{k}</span>
              <span className="min-w-0 flex-1 break-words">{v}</span>
            </div>
          ))}
        </Card>

        {resent && <p className="mt-4 text-base text-muted">{resent}</p>}

        <div className="mt-5 flex flex-wrap justify-center gap-2">
          {unverified && (
            <Button variant="primary" disabled={sending} onClick={() => void resend()}>
              <Send size={15} />
              {t('확인 메일 다시 보내기')}
            </Button>
          )}
          <Button onClick={() => void refreshMe()}>
            <RefreshCw size={15} />
            {t('상태 새로고침')}
          </Button>
          {contact && (
            <Button
              title={contact}
              onClick={() =>
                (window.location.href = `mailto:${contact}?subject=${encodeURIComponent(
                  `[KloudChat] ${t('가입 문의')} — ${user?.email ?? ''}`,
                )}`)
              }
            >
              <Mail size={15} />
              {t('관리자에게 문의')}
            </Button>
          )}
          <Button variant="ghost" onClick={() => void logout()}>
            <LogOut size={15} />
            {t('로그아웃')}
          </Button>
        </div>

        {!suspended && (
          <p className="mt-6 text-xs text-faint">
            {unverified
              ? t('이 화면은 15초마다 상태를 확인합니다. 메일의 링크를 누르면 자동으로 다음 화면으로 이동합니다.')
              : t('이 화면은 15초마다 상태를 확인합니다. 승인되면 자동으로 다음 화면으로 이동합니다.')}
          </p>
        )}
        <LegalLinks items={legal} className="mt-6 justify-center" />
      </div>
    </div>
  )
}
