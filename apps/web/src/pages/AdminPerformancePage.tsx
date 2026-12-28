import { Link } from 'react-router-dom'
import { Badge, Card } from '@/components/ui'
import { currentLocale } from '@/lib/i18n'
import { useT } from '@/lib/useT'
import { cn, serviceTimeZone } from '@/lib/utils'
import { LEVEL_TONE, levelLabel, statusLabel, usePerfOverview } from './perf/data'
import { PERF_HOME, fmt, num } from './perf/format'
import { CollectorNote, LevelIcon, Meter, ModelLatencyTable, PerfScreen, Section, Tile } from './perf/shared'

/** Host, API and models on one screen; trends and details on the screens it links to. */
export function AdminPerformancePage() {
  const t = useT()
  const perf = usePerfOverview()
  const { data } = perf
  const status = data?.status ?? 'ok'
  const th = data?.thresholds
  const host = `${PERF_HOME}/host`
  const models = `${PERF_HOME}/models`

  const disk = data?.host.disks[0]
  const streams = data?.replicas.reduce((s, r) => s + r.streams, 0) ?? 0
  const p95s = (data?.models ?? []).map((m) => m.latencyP95).filter((v): v is number => v !== null)
  const slowest = p95s.length ? Math.max(...p95s) : null
  const calls = data?.models.reduce((s, m) => s + m.calls, 0) ?? 0
  const errors = data?.models.reduce((s, m) => s + m.errors, 0) ?? 0
  const enoughCalls = calls >= (th?.errorMinCalls ?? 20)
  const errorRate = calls ? (100 * errors) / calls : null
  const load = data?.host.load1 ?? null
  const cpus = data?.host.cpus ?? null

  return (
    <PerfScreen
      perf={perf}
      description={t('호스트와 API의 현재 상태, 모델별 호출량과 지연입니다.')}
    >
      {/* Verdict first: one line each, details on the host screen. */}
      <Card
        data-testid="perf-status"
        className={cn('p-4', status === 'critical' && 'border-danger/40', status === 'warn' && 'border-warn/40')}
      >
        <div className="flex flex-wrap items-center gap-2">
          <LevelIcon level={status} size={20} />
          <span className="text-lg font-semibold">{statusLabel(status, t)}</span>
          <span className="text-sm text-muted">
            {data?.verdicts.length
              ? t.n('진단 {n}건', data.verdicts.length)
              : t('기준을 초과한 항목이 없습니다')}
          </span>
          {data?.collector.lastSampleAt && (
            <span className="ml-auto text-xs text-faint">
              {t('마지막 수집')} {new Date(data.collector.lastSampleAt).toLocaleTimeString(currentLocale(), {
                timeZone: serviceTimeZone(),
              })}
            </span>
          )}
        </div>
        {data && data.verdicts.length > 0 && (
          <ul className="mt-3 divide-y divide-line rounded-control border border-line">
            {data.verdicts.map((v, i) => (
              <li key={`${v.code}-${i}`} className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 px-3 py-2 text-sm">
                <LevelIcon level={v.level} />
                <span className="font-medium">{v.title}</span>
                <Badge tone={LEVEL_TONE[v.level]}>{levelLabel(v.level, t)}</Badge>
                <span className="min-w-0 flex-1 truncate text-muted max-sm:basis-full" title={v.action}>
                  {v.action}
                </span>
                <Link to={`${host}#verdicts`} className="ml-auto shrink-0 text-accent hover:underline">
                  {t('자세히')}
                </Link>
              </li>
            ))}
          </ul>
        )}
        <CollectorNote perf={perf} />
      </Card>

      {data && (
        <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
          <Tile
            to={host}
            label={t('CPU')}
            value={fmt(data.host.cpuPercent, '%')}
            sub={`${t('최고')} ${fmt(data.host.cpuPeak, '%')} · ${num(data.host.cpus ?? 0, 0)} ${t('코어')}`}
            meter={<Meter value={data.host.cpuPercent} warn={70} critical={90} />}
          />
          <Tile
            to={host}
            label={t('메모리')}
            value={fmt(data.host.memPercent, '%')}
            sub={`${fmt(data.host.memUsed, 'bytes')} / ${fmt(data.host.memTotal, 'bytes')}`}
            meter={<Meter value={data.host.memPercent} warn={th?.memMax ? th.memMax - 10 : 80} critical={th?.memMax} />}
          />
          <Tile
            to={host}
            label={disk ? `${t('디스크')} · ${disk.label}` : t('디스크')}
            value={fmt(disk?.usedPercent, '%')}
            sub={disk ? `${t('남음')} ${fmt(disk.free, 'bytes')}` : undefined}
            meter={disk && <Meter value={disk.usedPercent} warn={th?.diskWarn} critical={th?.diskCritical} />}
          />
          <Tile
            to={host}
            label={t('부하(1분)')}
            value={fmt(load, '')}
            sub={t('코어 수보다 크면 작업 대기 발생')}
            tone={load !== null && cpus !== null && load > cpus ? 'warn' : undefined}
          />
          <Tile
            to={models}
            label={t('동시 스트림')}
            value={num(streams, 0)}
            sub={t('API 복제본 {n}개').replace('{n}', String(data.replicas.length))}
          />
          <Tile
            to={models}
            label={t('모델 p95')}
            value={fmt(slowest, 's')}
            sub={t('가장 느린 모델 기준')}
          />
          <Tile
            to={models}
            label={t('모델 오류율')}
            value={fmt(errorRate, '%')}
            sub={
              errorRate !== null && !enoughCalls
                ? t.n('호출 {n}건 · 표본 부족', Math.round(calls))
                : t.n('호출 {n}건', Math.round(calls))
            }
            tone={errorRate !== null && enoughCalls && errorRate >= (th?.errorRateMax ?? 5) ? 'danger' : undefined}
          />
        </div>
      )}

      {data && (
        <Section
          title={t('모델별 호출과 지연')}
          hint={t('모든 모델 호출의 LiteLLM 요청 기록을 집계합니다.')}
          action={
            <Link to={models} className="text-accent hover:underline">
              {t('추이 보기')}
            </Link>
          }
        >
          <ModelLatencyTable
            rows={data.models}
            errorRateMax={th?.errorRateMax ?? 5}
            errorMinCalls={th?.errorMinCalls ?? 20}
            empty={
              data.collector.modelLogAt ? t('이 기간의 모델 호출 기록이 없습니다.') : t('LiteLLM 요청 기록을 아직 불러오지 못했습니다.')
            }
          />
        </Section>
      )}
    </PerfScreen>
  )
}
