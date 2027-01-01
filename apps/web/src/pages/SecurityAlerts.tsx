import { ShieldAlert, ShieldCheck } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, Card } from '@/components/ui'
import { errorMessage, securityApi, type SecurityAlertKind, type SecurityAlertRow, type SecurityState } from '@/lib/api'
import { useIssues } from '@/lib/issues'
import { formatDateTime } from '@/lib/utils'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'

const TITLE: Record<SecurityAlertKind, string> = {
  login_locked: '로그인 연속 실패로 계정 잠김',
  login_spray: '한 IP 주소에서 여러 계정의 로그인 실패',
  token_reuse: '이미 사용한 로그인 토큰의 재사용',
  admin_granted: '관리자 권한 부여',
  audit_tampered: '감사 로그 위·변조 의심',
  audit_restarted: '감사 로그 보호를 새로 시작함',
  log_output: '로그 저장 또는 전송 실패',
}

/** What to do about it, where the title alone does not say. */
const ADVICE: Partial<Record<SecurityAlertKind, string>> = {
  token_reuse: '로그인 정보가 유출되었을 수 있습니다. 비밀번호를 재설정하세요.',
  audit_tampered: '데이터베이스에서 기록이 직접 수정되거나 삭제되었을 수 있습니다. 로그 파일이나 로그 서버의 사본과 비교하세요.',
  audit_restarted: '업데이트나 KCHAT_SECRET_KEY 변경 직후라면 정상입니다.',
}

/** What the security watch found, above the audit log; nothing when all is well. */
export function SecurityAlerts() {
  const t = useT()
  const [state, setState] = useState<SecurityState | null>(null)
  const [busy, setBusy] = useState(false)
  const setToast = useStore((s) => s.setToast)
  const refreshUnread = useIssues((s) => s.refreshUnread)

  useEffect(() => {
    let live = true
    securityApi.state().then(
      (next) => live && Array.isArray(next?.alerts) && setState(next),
      () => {},
    )
    return () => {
      live = false
    }
  }, [])

  const run = async (ask: () => Promise<SecurityState>) => {
    setBusy(true)
    try {
      setState(await ask())
      void refreshUnread()
    } catch (err) {
      setToast({ text: errorMessage(err, t('처리하지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
    } finally {
      setBusy(false)
    }
  }

  const facts = ({ kind, subject, detail, count, lastAt }: SecurityAlertRow) =>
    [
      kind === 'log_output' ? t(subject === 'file' ? '로그 파일' : '로그 서버') : subject,
      detail.ip && `IP ${detail.ip}`,
      detail.by && t('부여한 사람: {name}').replace('{name}', detail.by),
      detail.accounts && t.n('계정 {n}개', detail.accounts),
      !!detail.changed && t('수정 {n}건').replace('{n}', String(detail.changed)),
      !!detail.missing && t('삭제 {n}건').replace('{n}', String(detail.missing)),
      !!detail.unsealed && t('끼워 넣음 {n}건').replace('{n}', String(detail.unsealed)),
      count > 1 && t.n('{n}회 발생', count),
      formatDateTime(lastAt),
    ]
      .filter(Boolean)
      .join(' · ')

  if (!state) return null
  const { alerts, check } = state
  return (
    <section className="mb-4 space-y-2" aria-label={t('보안 알림')}>
      {alerts.length > 0 && (
        <Card className="divide-y divide-line" data-testid="security-alerts">
          <div className="flex items-center gap-2 px-4 py-2.5">
            <ShieldAlert size={15} className="shrink-0 text-danger" />
            <h2 className="min-w-0 flex-1 text-base font-medium">
              {t('보안 알림 {n}건').replace('{n}', String(alerts.length))}
            </h2>
            {alerts.length > 1 && (
              <Button size="sm" disabled={busy} onClick={() => void run(() => securityApi.acknowledge(alerts.map((a) => a.id)))}>
                {t('모두 확인 완료')}
              </Button>
            )}
          </div>
          {alerts.map((alert) => (
            <div key={alert.id} className="flex items-start gap-3 px-4 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="text-base font-medium">{t(TITLE[alert.kind] ?? alert.kind)}</p>
                <p className="text-sm break-words text-muted">{facts(alert)}</p>
                {ADVICE[alert.kind] && <p className="text-sm text-muted">{t(ADVICE[alert.kind]!)}</p>}
              </div>
              <Button size="sm" disabled={busy} onClick={() => void run(() => securityApi.acknowledge([alert.id]))}>
                {t('확인 완료')}
              </Button>
            </div>
          ))}
        </Card>
      )}
      {check && (
        <p className={`flex flex-wrap items-center gap-1.5 text-sm ${check.ok ? 'text-faint' : 'text-danger'}`}>
          {check.ok ? <ShieldCheck size={13} /> : <ShieldAlert size={13} />}
          {t(check.ok ? '위·변조 검사 이상 없음' : '위·변조 의심')} · {formatDateTime(check.at)}
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => void run(securityApi.check)}>
            {t('지금 검사')}
          </Button>
        </p>
      )}
    </section>
  )
}
