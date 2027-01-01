import { Navigate, useSearchParams } from 'react-router-dom'
import { PageBody } from '@/components/layout/AppShell'
import { TopBar } from '@/components/layout/TopBar'
import { PageHeader } from '@/components/ui'
import { AuditLog } from '@/pages/AuditLog'
import { SecurityAlerts } from '@/pages/SecurityAlerts'
import { useT } from '@/lib/useT'

export function AdminGovernancePage() {
  const t = useT()
  // `?account=…`: the trail filtered to one account.
  const [params] = useSearchParams()

  // `?tab=policy`: the policies, under 시스템 설정 › 보안.
  if (params.get('tab') === 'policy') return <Navigate to="/admin/system/policy" replace />

  return (
    <>
      <TopBar left={<span className="text-base font-medium">{t('감사 로그')}</span>} />
      <PageBody>
        <PageHeader
          title={t('감사 로그')}
          description={t('누가 언제 무엇을 했는지 확인할 수 있습니다. 관리·시스템 기록과 사용자 활동을 나누어 보여 줍니다.')}
        />
        <SecurityAlerts />
        <AuditLog account={params.get('account') ?? ''} />
      </PageBody>
    </>
  )
}
