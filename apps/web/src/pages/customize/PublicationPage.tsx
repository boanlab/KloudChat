import { Ban, Clock, Copy, ExternalLink, Loader2, PauseCircle, PlayCircle, RotateCcw, Trash2, Upload, XCircle } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Markdown } from '@/components/chat/Markdown'
import { HubTopBar } from '@/components/customize/DetailLayout'
import { PageBody } from '@/components/layout/AppShell'
import { AdminReadsCard, ApiTab, ChannelsCard } from '@/components/publishing/BotChannels'
import { ScopeList } from '@/components/publishing/ScopeList'
import { PublicationSettingsForm } from '@/components/publishing/PublicationSettingsForm'
import { CreditsField } from '@/components/publishing/ScopePicker'
import { Badge, Button, Card, ConfirmDialog, EmptyState, Field, Input, LoadingState, ReloadNotice, ResourceStatus, Select, Tabs } from '@/components/ui'
import { ListPager } from '@/components/ui/ListPager'
import {
  ApiError,
  errorMessage,
  publicationsApi,
  type BotConversationRow,
  type BotTranscriptMessage,
  type BotVisitor,
  type Publication,
  type PublicationStats,
} from '@/lib/api'
import { copyText } from '@/lib/clipboard'
import {
  botUrl,
  channelAllowed,
  CHANNELS,
  creditsCap,
  DEFAULT_CREDITS_PER_DAY,
  PAUSE_LABEL,
  reviewLine,
  SCOPE_ERROR,
  scopeState,
  SHOW_PROCESS_LABEL,
  STATUS_LABEL,
  toSettings,
  useBotAttention,
  VISIBILITIES,
  VISIBILITY_LABEL,
  type SettingsDraft,
} from '@/lib/publishing'
import { useServerPages } from '@/lib/useServerPages'
import { useResource } from '@/lib/useResource'
import { useMarkUnsaved } from '@/lib/unsaved'
import { useT } from '@/lib/useT'
import { cn, formatDate } from '@/lib/utils'

type Tab = 'overview' | 'conversations' | 'settings' | 'integrations'
const TABS: Tab[] = ['overview', 'conversations', 'settings', 'integrations']
const TAB_LABEL: Record<Tab, string> = {
  overview: '개요',
  conversations: '방문자 대화',
  settings: '설정',
  integrations: '연동',
}
/** Links to tabs that were folded into another: 통계 into 개요, 버전 into 설정, API into 연동. */
const FOLDED: Record<string, Tab> = { stats: 'overview', versions: 'settings', api: 'integrations' }

function draftOf(pub: Publication): SettingsDraft {
  return {
    title: pub.title,
    description: pub.description,
    greeting: pub.branding.greeting,
    prompts: pub.branding.suggestedPrompts.join('\n'),
    placeholder: pub.branding.placeholder,
    showProcess: pub.showProcess,
    showSources: pub.showSources,
    allowCopy: pub.allowCopy,
    retentionDays: pub.retentionDays,
    conversationView: pub.conversationView,
    limits: pub.limits,
  }
}

const day = (iso: string | null | undefined) => (iso ? formatDate(iso) : '')

/** Owner screen of a published bot. */
export function PublicationPage() {
  const t = useT()
  const navigate = useNavigate()
  const { publicationId = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const raw = params.get('tab') ?? ''
  const tab: Tab = TABS.includes(raw as Tab) ? (raw as Tab) : (FOLDED[raw] ?? 'overview')
  const [pub, setPub] = useState<Publication | null>(null)
  const [missing, setMissing] = useState(false)
  const [failed, setFailed] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const refreshBadge = useBotAttention((s) => s.refresh)

  const load = useCallback(async () => {
    try {
      setPub(await publicationsApi.get(publicationId))
      // Opening = seeing what changed: badge follows.
      void refreshBadge()
      setFailed(false)
    } catch (err) {
      // only a refusal says it is gone; the network or the server failing offers 다시 시도
      if (err instanceof ApiError && (err.status === 404 || err.status === 403)) setMissing(true)
      else setFailed(true)
    }
  }, [publicationId, refreshBadge])
  useEffect(() => {
    void load()
  }, [load])

  // Double click before re-render would publish twice.
  const running = useRef(false)
  const run = async (work: () => Promise<Publication | void>): Promise<boolean> => {
    if (running.current) return false
    running.current = true
    setBusy(true)
    setError(null)
    try {
      const next = await work()
      if (next) setPub(next)
      return true
    } catch (err) {
      const code = err instanceof ApiError ? err.detail : ''
      setError(SCOPE_ERROR[code] ? t(SCOPE_ERROR[code]) : errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
      return false
    } finally {
      running.current = false
      setBusy(false)
    }
  }

  if (missing) {
    return (
      <>
        <HubTopBar tab="agents" tabLabel="에이전트" title="" />
        <PageBody>
          <EmptyState icon={<PauseCircle size={18} />} title={t('이 챗봇을 찾을 수 없습니다')} description={t('삭제되었거나 볼 권한이 없는 챗봇입니다.')} />
        </PageBody>
      </>
    )
  }
  if (!pub) {
    return (
      <>
        <HubTopBar tab="agents" tabLabel="에이전트" title="" />
        <PageBody>
          {failed ? (
            <EmptyState
              icon={<PauseCircle size={18} />}
              title={t('챗봇을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')}
              action={<Button onClick={() => void load()}>{t('다시 시도')}</Button>}
            />
          ) : <LoadingState />}
        </PageBody>
      </>
    )
  }

  const paused = pub.status === 'paused'
  const active = pub.versions?.find((v) => v.active)
  // A request that is not a wider scope (a new version, channels) has no row of its own.
  const otherRequest = pub.reviewState && !pub.requestedVisibility ? reviewLine(pub, t) : ''
  const onlyMembers = pub.visibility === 'internal'
  const waiting = VISIBILITIES.some((id) => scopeState(pub, id) === 'pending')
  const badge = pub.status === 'approved' ? { tone: 'success' as const, text: t(VISIBILITY_LABEL[pub.visibility]) } : { tone: 'warn' as const, text: t(STATUS_LABEL[pub.status]) }

  return (
    <>
      <HubTopBar tab="agents" tabLabel="에이전트" title={pub.title} />
      <PageBody>
        <header className="flex flex-wrap items-start gap-3 border-b border-line pb-5">
          <div className="min-w-0 flex-1 max-sm:basis-32">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-semibold tracking-tight break-words">{pub.title}</h1>
              <Badge tone={badge.tone} data-testid="publication-badge">
                {badge.text}
              </Badge>
            </div>
            <p className="mt-1 text-sm text-faint">
              {t('챗봇')}
              {pub.agentName && (
                <>
                  {' · '}
                  <Link to={`/customize/agents/${pub.agentId}`} className="hover:underline">
                    {t('에이전트: {name}').replace('{name}', pub.agentName)}
                  </Link>
                </>
              )}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <a href={`/b/${pub.slug}`} target="_blank" rel="noreferrer" className="inline-flex h-9 items-center gap-1.5 rounded-control border border-line px-3 text-base hover:bg-elevated">
              <ExternalLink size={14} aria-hidden />
              {t('열기')}
            </a>
            {pub.status === 'approved' && (
              <Button disabled={busy} onClick={() => void run(() => publicationsApi.update(pub.id, { status: 'paused' }))}>
                <PauseCircle size={14} />
                {t('일시 중지')}
              </Button>
            )}
            {paused && pub.pauseReason !== 'admin' && (
              <Button variant="primary" disabled={busy} onClick={() => void run(() => publicationsApi.update(pub.id, { status: 'approved' }))}>
                <PlayCircle size={14} />
                {t('다시 열기')}
              </Button>
            )}
          </div>
        </header>

        {error && (
          <p role="alert" className="mt-4 rounded-control border border-danger/30 bg-danger/5 px-3 py-2 text-base text-danger">
            {error}
          </p>
        )}
        {paused && (
          <p role="status" className="mt-4 rounded-control border border-warn/30 bg-warn/5 px-3 py-2 text-base text-warn" data-testid="publication-paused">
            {t('일시 중지된 상태입니다. 방문자가 질문할 수 없습니다.')} {t(PAUSE_LABEL[pub.pauseReason] ?? '')}
            {pub.pauseReason === 'admin' && pub.reviewNote && ` ${t('사유: {reason}').replace('{reason}', pub.reviewNote)}`}
          </p>
        )}

        <div className="mt-5 space-y-3">
          <ScopeList
            key={pub.updatedAt}
            pub={pub}
            busy={busy}
            onRequest={(visibility, credits) => run(() => publicationsApi.setScope(pub.id, visibility, credits))}
            onNarrow={(visibility) => run(() => publicationsApi.setScope(pub.id, visibility))}
            onCancel={() => run(() => publicationsApi.withdrawRequest(pub.id))}
          />
          {otherRequest && (
            <div
              role="status"
              data-testid="publication-other-request"
              className={cn(
                'flex flex-wrap items-center gap-2 rounded-control border px-3 py-2 text-base',
                pub.reviewState === 'rejected' ? 'border-danger/30 bg-danger/5 text-danger' : 'border-accent/30 bg-accent-soft text-fg',
              )}
            >
              {pub.reviewState === 'rejected' ? <XCircle size={15} aria-hidden /> : <Clock size={15} aria-hidden />}
              <span className="min-w-0 flex-1 max-sm:basis-40">{otherRequest}</span>
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => void run(() => publicationsApi.withdrawRequest(pub.id))}>
                {pub.reviewState === 'rejected' ? t('닫기') : t('요청 취소')}
              </Button>
            </div>
          )}
          {!otherRequest && pub.reviewNote && !pub.reviewState && !(paused && pub.pauseReason === 'admin') && (
            <p role="status" className="rounded-control border border-line bg-elevated px-3 py-2 text-base text-muted" data-testid="publication-note">
              {t('관리자 메모: {reason}').replace('{reason}', pub.reviewNote)}
            </p>
          )}
        </div>

        <div className="mt-5">
          <Tabs
            tabs={TABS.map((id) => ({ id, label: t(TAB_LABEL[id]) }))}
            value={tab}
            onChange={(next) => setParams({ tab: next }, { replace: true })}
          />
        </div>

        <div className="pt-5">
          {tab === 'overview' && (
            <div className="space-y-4">
              <Card className="space-y-2 p-4">
                <p className="text-sm text-faint">{t('주소')}</p>
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <code className="min-w-0 flex-1 truncate text-sm" data-testid="publication-url">{botUrl(pub.slug)}</code>
                  <Button size="sm" variant="ghost" onClick={async () => setCopied(await copyText(botUrl(pub.slug)))}>
                    <Copy size={13} />
                    {copied ? t('복사됨') : onlyMembers || waiting ? t('구성원용 주소 복사') : t('복사')}
                  </Button>
                </div>
                {waiting && (
                  <p className="text-sm text-warn" data-testid="publication-url-warning">
                    {t('승인 전에는 조직 밖의 사람이 이 주소를 열 수 없습니다. 승인된 뒤에 보내세요.')}
                  </p>
                )}
              </Card>
              <StatsTab id={pub.id} />
              <div className="grid gap-4 sm:grid-cols-2">
                <Card className="space-y-1 p-4">
                  <p className="text-sm text-faint">{t('현재 버전')}</p>
                  <p className="text-base">
                    {active ? t('버전 {n}').replace('{n}', String(active.number)) : '—'}
                    {active && <span className="text-faint"> · {day(active.createdAt)}</span>}
                  </p>
                  {active && <p className="text-sm text-muted">{t('답변 모델: {model}').replace('{model}', active.model)}</p>}
                </Card>
                <Card className="space-y-1 p-4">
                  <p className="text-sm text-faint">{t('내가 볼 수 있는 정보')}</p>
                  <p className="text-base">
                    {pub.conversationView === 'on'
                      ? t('대화 열람: 방문자가 동의한 이후의 대화')
                      : t('통계와 방문자가 보낸 대화만')}
                  </p>
                  <p className="text-sm text-muted">{t.n('마지막 질문 후 {n}일이 지나면 대화가 삭제됩니다.', pub.retentionDays)}</p>
                </Card>
              </div>
              <Card className="space-y-1 p-4">
                <p className="text-sm text-faint">{t('방문자에게 표시되는 정보')}</p>
                <p className="text-base">
                  {t('답변 생성 과정')}: {t(SHOW_PROCESS_LABEL[pub.showProcess])} · {t('출처 목록')}: {pub.showSources ? t('보임') : t('숨김')} · {t('복사')}: {pub.allowCopy ? t('허용') : t('허용 안 함')}
                </p>
                <p className="text-sm text-muted">
                  {t('공유한 버전의 지침과 자료로만 답변하며 내 메모리는 사용하지 않습니다. 사용량은 내 크레딧에서 차감됩니다.')}
                </p>
              </Card>
              <AdminReadsCard pub={pub} />
            </div>
          )}
          {tab === 'conversations' && <ConversationsTab pub={pub} />}
          {tab === 'settings' && (
            <SettingsTab
              key={pub.id}
              pub={pub}
              busy={busy}
              onSave={(draft) => run(() => publicationsApi.update(pub.id, toSettings({
                ...draft,
                // saved on its own, under 한도 저장
                limits: { ...draft.limits, creditsPerDay: pub.limits.creditsPerDay },
              })))}
              onSaveCredits={(credits) => run(() => publicationsApi.setScope(pub.id, pub.visibility, credits))}
              onNew={(note) => run(() => publicationsApi.newVersion(pub.id, note))}
              onActivate={(versionId) => run(() => publicationsApi.activate(pub.id, versionId))}
              onDelete={() => setDeleting(true)}
            />
          )}
          {tab === 'integrations' && <IntegrationsTab pub={pub} onChange={setPub} />}
        </div>
      </PageBody>
      <ConfirmDialog
        open={deleting}
        onClose={() => setDeleting(false)}
        onConfirm={() =>
          void publicationsApi.remove(pub.id).then(() => navigate(pub.agentId ? `/customize/agents/${pub.agentId}` : '/customize?tab=agents'), (err) => setError(errorMessage(err, t('삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.'))))
        }
        title={t('이 챗봇 삭제')}
        description={t('챗봇과 모든 대화, 통계, 버전이 삭제됩니다. 에이전트는 유지됩니다.')}
      />
    </>
  )
}

/** Channels the current scope can carry, with one line on what unlocks the rest. */
function IntegrationsTab({ pub, onChange }: { pub: Publication; onChange: (next: Publication) => void }) {
  const t = useT()
  const available = CHANNELS.filter((c) => channelAllowed(pub.visibility, c))
  const keyed = available.some((c) => c !== 'embed')
  return (
    <div className="max-w-3xl space-y-4" data-testid="publication-integrations">
      {available.length < CHANNELS.length && (
        <p role="status" className="rounded-control border border-line bg-elevated px-3 py-2 text-base text-muted" data-testid="integrations-unlock">
          {available.length === 0
            ? t('다른 사이트에 추가, API, MCP 연동은 「링크를 아는 사람」이나 「누구나」에게 공유하면 사용할 수 있습니다.')
            : t('「누구나」에게 공유하면 챗봇을 다른 사이트에 추가할 수 있습니다.')}
        </p>
      )}
      {available.length > 0 && <ChannelsCard key={`channels-${pub.updatedAt}`} pub={pub} onChange={onChange} channels={available} />}
      {keyed && <ApiTab pub={pub} />}
    </div>
  )
}

function StatsTab({ id }: { id: string }) {
  const t = useT()
  const [days, setDays] = useState(30)
  // Another period never shows the last one's numbers: loading, or 다시 시도 when it failed.
  const loaded = useResource(() => publicationsApi.stats(id, days), [id, days])
  const stats: PublicationStats | null = loaded.status === 'ok' ? loaded.data : null
  const max = useMemo(() => Math.max(1, ...(stats?.daily ?? []).map((d) => d.turns)), [stats])
  const period = (
    <Select value={String(days)} onChange={(e) => setDays(Number(e.target.value))} aria-label={t('기간')} className="w-32">
      {[7, 30, 90].map((d) => (
        <option key={d} value={d}>
          {t.n('최근 {n}일', d)}
        </option>
      ))}
    </Select>
  )
  if (!stats) {
    return (
      <div className="space-y-5">
        <div className="flex justify-end">{period}</div>
        <ResourceStatus resource={loaded} failed={t('통계를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')} />
      </div>
    )
  }
  const cards: [string, number][] = [
    ['질문', stats.totals.turns],
    ['대화', stats.totals.conversations],
    ['방문자', stats.totals.visitorsAll],
    ['답변하지 못한 질문', stats.totals.unanswered],
    ['👍', stats.totals.up],
    ['👎', stats.totals.down],
  ]
  return (
    <div className="space-y-5" data-testid="publication-stats">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted">{t('개별 대화는 볼 수 없으며 아래 통계만 표시됩니다. 질문에 포함된 개인정보는 가려집니다.')}</p>
        {period}
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {cards.map(([label, value]) => (
          <Card key={label} className="p-3">
            <p className="text-sm text-faint">{t(label)}</p>
            <p className="text-xl font-semibold tabular-nums">{value.toLocaleString()}</p>
          </Card>
        ))}
      </div>
      <Card className="p-4">
        <p className="mb-3 text-base font-medium">{t('일별 질문 수')}</p>
        <div className="flex h-28 items-end gap-0.5" role="img" aria-label={t('일별 질문 수')}>
          {stats.daily.map((d) => (
            <div key={d.date} className="flex-1 rounded-t-sm bg-accent/70" style={{ height: `${(d.turns / max) * 100}%`, minHeight: d.turns ? 2 : 0 }} title={`${d.date} · ${d.turns}`} />
          ))}
        </div>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4">
          <p className="mb-2 text-base font-medium">{t('자주 나온 주제')}</p>
          {stats.topics.length === 0 ? (
            <p className="text-sm text-faint">{t('아직 없습니다.')}</p>
          ) : (
            <ul className="flex flex-wrap gap-1.5" data-testid="publication-topics">
              {stats.topics.map((topic) => (
                <li key={topic.word} className="rounded-full border border-line px-2.5 py-0.5 text-sm">
                  {topic.word} <span className="text-faint">{topic.count}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card className="p-4">
          <p className="mb-2 text-base font-medium">{t('답변하지 못한 질문')}</p>
          {stats.unanswered.length === 0 ? (
            <p className="text-sm text-faint">{t('아직 없습니다.')}</p>
          ) : (
            <ul className="space-y-1.5" data-testid="publication-unanswered">
              {stats.unanswered.map((q, i) => (
                <li key={i} className="text-sm">
                  {q.text} <span className="text-faint">· {day(q.at)}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-xs text-faint">{t('자료에 없는 질문이 반복되면 자료를 추가한 뒤 새 버전으로 공유하세요.')}</p>
        </Card>
      </div>
    </div>
  )
}

function ConversationsTab({ pub }: { pub: Publication }) {
  const t = useT()
  const [open, setOpen] = useState<(BotConversationRow & { messages: BotTranscriptMessage[] }) | null>(null)
  // A page at a time: a busy bot holds far more than one screen.
  const list = useServerPages<BotConversationRow>({
    keys: [pub.id],
    fetch: async (offset, limit) => {
      const page = await publicationsApi.conversationsPage(pub.id, { limit, offset })
      return { items: page.items, total: page.total }
    },
  })
  const rows = list.rows
  if (list.failed) return <ReloadNotice onRetry={() => void list.load()} />
  if (list.loading) return <LoadingState />
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">
        {pub.conversationView === 'on'
          ? t('방문자가 보낸 대화와 대화 열람에 동의한 이후의 대화가 표시됩니다. 개인정보는 가려집니다.')
          : t('방문자가 「만든 사람에게 보내기」로 보낸 대화만 표시됩니다. 개인정보는 가려집니다.')}
      </p>
      {rows.length > 0 && (
        <p className="text-sm text-faint">{t.n('대화 {n}개', list.total)}</p>
      )}
      {rows.length === 0 ? (
        <EmptyState icon={<Upload size={18} />} title={t('받은 대화가 없습니다')} />
      ) : (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,18rem)_minmax(0,1fr)]">
          <div className="min-w-0">
          <ul className="space-y-1" data-testid="publication-conversations">
            {rows.map((row) => (
              <li key={row.id}>
                <button
                  type="button"
                  onClick={() => void publicationsApi.conversation(pub.id, row.id).then(setOpen)}
                  className={cn(
                    'w-full rounded-control border px-3 py-2 text-left text-base transition-colors',
                    open?.id === row.id ? 'border-accent bg-accent-soft' : 'border-line hover:bg-elevated',
                  )}
                >
                  <span className="block truncate">{row.title || t('제목 없음')}</span>
                  <span className="block text-xs text-faint">
                    {row.sharedAt ? t('{date} 보냄').replace('{date}', day(row.sharedAt)) : t('대화 열람')} · {t.n('질문 {n}개', row.turns ?? 0)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <ListPager paging={list.paging} total={list.total} label={t('대화 페이지')} />
          </div>
          <Card className="min-w-0 p-4">
            {open ? (
              <div className="space-y-4" data-testid="publication-transcript">
                {open.visitor && (
                  <VisitorBar
                    visitor={open.visitor}
                    onBlock={async () => {
                      const visitor = await publicationsApi.block(pub.id, open.id)
                      setOpen({ ...open, visitor })
                    }}
                  />
                )}
                {open.messages.map((m) => (
                  <div key={m.id} className={cn(m.role === 'user' && 'rounded-card bg-elevated px-3 py-2')}>
                    <p className="mb-1 text-xs font-medium text-faint">
                      {m.role === 'user' ? t('질문') : t('답변')}
                      {m.rating === 'up' && ' · 👍'}
                      {m.rating === 'down' && ' · 👎'}
                    </p>
                    <Markdown>{m.content}</Markdown>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-base text-faint">{t('왼쪽에서 대화를 선택하세요.')}</p>
            )}
          </Card>
        </div>
      )}
    </div>
  )
}

function visitorName(visitor: BotVisitor, t: (s: string) => string): string {
  const who = visitor.member ? t('구성원') : visitor.byKey ? t('API·MCP 키') : t('로그인하지 않음')
  return `${t('방문자 {label}').replace('{label}', visitor.label)} · ${who}`
}

/** Sender as far as the owner may know; block. */
function VisitorBar({ visitor, onBlock }: { visitor: BotVisitor; onBlock: () => Promise<void> }) {
  const t = useT()
  const [asking, setAsking] = useState(false)
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-line pb-3 text-sm" data-testid="publication-visitor">
      <span className="min-w-0 flex-1 max-sm:basis-32 text-muted">{visitorName(visitor, t)}</span>
      {visitor.blocked ? (
        <Badge tone="danger">{t('차단됨')}</Badge>
      ) : (
        <Button size="sm" variant="ghost" onClick={() => setAsking(true)}>
          <Ban size={13} />
          {t('이 방문자 차단')}
        </Button>
      )}
      <ConfirmDialog
        open={asking}
        onClose={() => setAsking(false)}
        onConfirm={() => void onBlock().finally(() => setAsking(false))}
        title={t('이 방문자 차단')}
        confirmLabel={t('이 방문자 차단')}
        description={t('이 방문자는 더 이상 챗봇에 질문할 수 없습니다. 설정에서 언제든 차단을 해제할 수 있습니다.')}
      />
    </div>
  )
}

/** Blocked visitors; unblock. */
function BlockedVisitors({ pub }: { pub: Publication }) {
  const t = useT()
  const [rows, setRows] = useState<BotVisitor[] | null>(null)
  useEffect(() => {
    publicationsApi.blocked(pub.id).then(setRows).catch(() => setRows([]))
  }, [pub.id])
  return (
    <Card className="space-y-2 p-4" data-testid="publication-blocked">
      <p className="text-base font-medium">{t('차단한 방문자')}</p>
      {rows === null ? null : rows.length === 0 ? (
        <p className="text-sm text-faint">{t('차단한 방문자가 없습니다. 방문자 대화에서 차단할 수 있습니다.')}</p>
      ) : (
        <ul className="divide-y divide-line">
          {rows.map((v) => (
            <li key={v.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
              <span className="min-w-0 flex-1 max-sm:basis-32">{visitorName(v, t)}</span>
              <span className="text-faint">{day(v.blockedAt)}</span>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => void publicationsApi.unblock(pub.id, v.id).then(() => setRows(rows.filter((x) => x.id !== v.id)))}
              >
                {t('차단 해제')}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function VersionsTab({
  pub,
  busy,
  onNew,
  onActivate,
}: {
  pub: Publication
  busy: boolean
  onNew: (note: string) => Promise<unknown>
  onActivate: (versionId: string) => Promise<unknown>
}) {
  const t = useT()
  const [note, setNote] = useState('')
  const outside = pub.visibility !== 'internal'
  return (
    <div className="space-y-4">
      <Card className="space-y-3 p-4">
        <p className="text-base font-medium">{t('현재 에이전트로 새 버전 공유')}</p>
        <p className="text-sm text-muted">{t('현재 지침, 자료, 검사 설정으로 새 버전을 만듭니다. 언제든 이전 버전으로 되돌릴 수 있습니다.')}</p>
        {outside && (
          <p className="text-sm text-warn">{t('로그인하지 않은 사람도 사용할 수 있는 챗봇입니다. 새 버전은 관리자 승인 후 적용되며, 그전까지는 기존 승인 버전이 답변합니다.')}</p>
        )}
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-0 flex-1 max-sm:basis-32">
            <Field label={t('변경 내용 메모')}>
              <Input value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} placeholder={t('예: 2026학년도 학칙으로 교체')} />
            </Field>
          </div>
          <Button variant="primary" disabled={busy} onClick={() => void onNew(note).then(() => setNote(''))}>
            {busy ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
            {t('새 버전 공유')}
          </Button>
        </div>
      </Card>
      <Card className="divide-y divide-line" data-testid="publication-versions">
        {(pub.versions ?? []).map((v) => (
          <div key={v.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
            <div className="min-w-0 flex-1 max-sm:basis-32">
              <p className="flex items-center gap-2 text-base font-medium">
                {t('버전 {n}').replace('{n}', String(v.number))}
                {v.active && <Badge tone="success">{t('현재 버전')}</Badge>}
                {v.pending && <Badge tone="accent">{t('승인 대기')}</Badge>}
                {outside && v.approvedAt && !v.pending && <Badge>{t('승인됨')}</Badge>}
              </p>
              <p className="text-sm text-faint">
                {day(v.createdAt)} · {t.n('자료 {n}개', v.summary.knowledge?.length ?? 0)} · {v.model}
                {v.note && ` · ${v.note}`}
              </p>
            </div>
            {!v.active && !v.pending && (
              <Button size="sm" disabled={busy} onClick={() => void onActivate(v.id)}>
                <RotateCcw size={13} />
                {t('이 버전으로 되돌리기')}
              </Button>
            )}
          </div>
        ))}
      </Card>
    </div>
  )
}

function SettingsTab({
  pub,
  busy,
  onSave,
  onSaveCredits,
  onNew,
  onActivate,
  onDelete,
}: {
  pub: Publication
  busy: boolean
  onSave: (draft: SettingsDraft) => Promise<boolean>
  onSaveCredits: (credits: number) => Promise<unknown>
  onNew: (note: string) => Promise<unknown>
  onActivate: (versionId: string) => Promise<unknown>
  onDelete: () => void
}) {
  const t = useT()
  // Null until edited: another action on the page (한도, 일시 중지, 새 버전) keeps the edits.
  const [edited, setEdited] = useState<SettingsDraft | null>(null)
  const draft = edited ?? draftOf(pub)
  useMarkUnsaved(`publication-settings:${pub.id}`, edited !== null)
  const [credits, setCredits] = useState(String(pub.limits.creditsPerDay ?? DEFAULT_CREDITS_PER_DAY))
  const cap = creditsCap(credits)
  const viewChanged = draft.conversationView !== pub.conversationView || draft.retentionDays !== pub.retentionDays
  return (
    <div className="max-w-2xl space-y-6">
      <PublicationSettingsForm draft={draft} defaults={pub.defaults} onChange={setEdited} viewChanged={viewChanged} />
      <div className="flex justify-end">
        <Button variant="primary" disabled={busy} onClick={() => void onSave(draft).then((ok) => ok && setEdited(null))}>
          {t('저장')}
        </Button>
      </div>
      {pub.visibility !== 'internal' && (
        <Card className="space-y-3 p-4" data-testid="publication-credits">
          <CreditsField credits={credits} onCredits={setCredits} />
          <div className="flex justify-end">
            <Button disabled={busy || cap === undefined || cap === pub.limits.creditsPerDay} onClick={() => cap !== undefined && void onSaveCredits(cap)}>
              {t('한도 저장')}
            </Button>
          </div>
        </Card>
      )}
      <section className="space-y-3" aria-label={t('버전')} data-testid="publication-versions-section">
        <h2 className="text-base font-semibold">{t('버전')}</h2>
        <VersionsTab pub={pub} busy={busy} onNew={onNew} onActivate={onActivate} />
      </section>
      <BlockedVisitors pub={pub} />
      <Card className="flex flex-wrap items-center gap-3 border-danger/30 p-4">
        <div className="min-w-0 flex-1 max-sm:basis-32">
          <p className="text-base font-medium">{t('이 챗봇 삭제')}</p>
          <p className="text-sm text-muted">{t('챗봇과 모든 대화, 통계, 버전이 삭제됩니다. 에이전트는 유지됩니다.')}</p>
        </div>
        <Button variant="danger" onClick={onDelete}>
          <Trash2 size={14} />
          {t('삭제')}
        </Button>
      </Card>
    </div>
  )
}
