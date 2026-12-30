import { CircleCheck, RotateCcw, TriangleAlert, UserCog } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Button, Card, ConfirmDialog } from '@/components/ui'
import { ApiError, adminApi, type ModelPicksReport } from '@/lib/api'
import { useT } from '@/lib/useT'

type Scope = 'unavailable' | 'all'

function refusal(err: unknown, t: (s: string) => string): string {
  const detail = err instanceof ApiError ? err.detail : ''
  if (detail === 'model_catalogue_unavailable') {
    return t('KloudLLM에서 모델 목록을 불러오지 못해 확인할 수 없습니다. 연결을 확인한 뒤 다시 시도하세요.')
  }
  if (detail === 'default_model_unavailable') {
    return t('챗 기본 모델을 현재 사용할 수 없습니다. 위에서 기본 모델을 바꿔 저장한 뒤 다시 시도하세요.')
  }
  return t('처리하지 못했습니다. 잠시 뒤 다시 시도하세요.')
}

/** Accounts, conversations and agents left on a model the gateway dropped, and their reset to the defaults above. */
export function ModelPicksSection() {
  const t = useT()
  const [report, setReport] = useState<ModelPicksReport | null>(null)
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState<Scope | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)

  const run = useCallback(async (work: () => Promise<ModelPicksReport>) => {
    setBusy(true)
    setError(null)
    setDone(null)
    try {
      setReport(await work())
    } catch (err) {
      setError(refusal(err, t))
    } finally {
      setBusy(false)
    }
  }, [t])

  useEffect(() => {
    void run(adminApi.modelPicks)
  }, [run])

  const counts = (row: { users: number; conversations: number; agents: number }) => [
    row.users > 0 && t.n('사용자 {n}명', row.users),
    row.conversations > 0 && t.n('대화 {n}개', row.conversations),
    row.agents > 0 && t.n('에이전트 {n}개', row.agents),
  ].filter(Boolean).join(' · ')

  const reset = (scope: Scope) => run(async () => {
    const { changed, ...next } = await adminApi.resetModelPicks(scope)
    const words = counts(changed)
    setDone(words ? t('재설정했습니다: {counts}').replace('{counts}', words) : t('재설정할 항목이 없습니다.'))
    return next
  })

  const resettable = report ? report.users + report.conversations + report.agents : 0

  return (
    <Card className="space-y-4 p-4" data-section="model-picks">
      <div className="flex items-start gap-3">
        <div className="grid size-9 shrink-0 place-items-center rounded-control bg-accent-soft text-accent max-sm:hidden">
          <UserCog size={17} />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-base font-medium">{t('사용자 모델 재설정')}</p>
          <p className="text-sm text-muted">
            {t('KloudLLM에서 없어진 모델이 저장된 곳을 찾아 위의 기본 모델로 되돌립니다.')}
          </p>
        </div>
        <Button variant="ghost" size="sm" disabled={busy} onClick={() => void run(adminApi.modelPicks)}>
          <RotateCcw size={14} />
          {t('다시 확인')}
        </Button>
      </div>

      {report && report.models.length === 0 && (
        <p className="flex items-center gap-2 border-t border-line pt-4 text-base text-muted">
          <CircleCheck size={15} className="shrink-0 text-success" />
          {t('없어진 모델이 저장된 곳이 없습니다.')}
        </p>
      )}
      {report && report.models.length > 0 && (
        <ul className="divide-y divide-line border-t border-line" aria-label={t('없어진 모델')}>
          {report.models.map((row) => (
            <li key={row.id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2.5">
              <span className="min-w-0 font-mono text-sm break-all">{row.id}</span>
              <span className="text-sm text-muted">
                {counts(row)}
              </span>
            </li>
          ))}
        </ul>
      )}
      {report && report.lockedOut > 0 && (
        <p className="flex items-start gap-2 text-sm text-warn">
          <TriangleAlert size={14} className="mt-0.5 shrink-0" />
          {t.n('사용자 {n}명은 허용된 모델이 모두 없어져 모델을 사용할 수 없습니다. 사용자 관리의 「사용 가능한 모델」에서 다시 선택하세요.', report.lockedOut)}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-4">
        {error && <p className="min-w-0 flex-1 basis-full text-sm text-danger sm:basis-0" role="alert">{error}</p>}
        {done && !error && <p className="min-w-0 flex-1 basis-full text-sm text-success sm:basis-0" role="status">{done}</p>}
        <Button disabled={busy || !report || (report.choosing === 0 && resettable === 0)} onClick={() => setAsking('all')}>
          {t('모든 사용자 재설정')}
        </Button>
        <Button variant="primary" disabled={busy || resettable === 0} onClick={() => setAsking('unavailable')}>
          {t('없어진 모델만 재설정')}
        </Button>
      </div>

      <ConfirmDialog
        open={asking !== null}
        onClose={() => setAsking(null)}
        onConfirm={() => asking && void reset(asking)}
        title={asking === 'all' ? t('모든 사용자 재설정') : t('없어진 모델만 재설정')}
        description={asking === 'all'
          ? t.n('사용자 {n}명이 직접 고른 기본 모델을 모두 지우고 관리자가 정한 기본 모델로 되돌립니다. 되돌릴 수 없습니다. 기존 대화와 에이전트는 없어진 모델을 쓰던 것만 바뀝니다.', report?.choosing ?? 0)
          : t('없어진 모델이 저장된 사용자, 대화, 에이전트만 기본 모델로 되돌립니다. 되돌릴 수 없습니다. 다른 선택은 그대로 유지됩니다.')}
        confirmLabel={t('재설정')}
      />
    </Card>
  )
}
