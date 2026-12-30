import { MessageSquare, Plus, Search, Trash2, TriangleAlert } from 'lucide-react'
import { Fragment, useCallback, useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  Badge,
  Button,
  ConfirmDialog,
  EmptyState,
  Input,
  Modal,
  ReloadNotice,
} from '@/components/ui'
import { kindMeta } from '@/lib/kinds'
import { errorMessage, historyApi, searchApi, type SearchRun } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useStore } from '@/store/useStore'
import { DeleteFilesChoice } from '@/components/files/DeleteFilesChoice'
import { PageBody } from '@/components/layout/AppShell'
import { SelectToggle } from '@/components/ui/BulkSelect'
import { TopBar } from '@/components/layout/TopBar'
import { dayLabel, dayOf } from '@/lib/days'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { useT } from '@/lib/useT'
import type { SessionKind } from '@/types'
import { RelTime } from '@/components/ui/RelTime'
import { ListSkeleton } from '@/components/ui/Skeleton'
import { Pager } from '@/components/ui/Pager'

/** Server pages list and search alike. */
const PAGE_SIZE = 50

interface Row {
  id: string
  kind: SessionKind
  title: string
  updatedAt: string
  /** Search: marked window of the matching message. */
  snippet?: SearchRun[]
}

interface Listing {
  rows: Row[]
  total: number
  page: number
}

/** Search reads titles and messages. */
export function HistoryPage() {
  const t = useT()
  const deleteSessions = useStore((s) => s.deleteSessions)
  const navigate = useNavigate()
  // 「대화 기록에서 보기」 carries its words here; words and page live in the address.
  const [params, setParams] = useSearchParams()
  const urlQuery = params.get('q') ?? ''
  const page = Math.max(1, Number.parseInt(params.get('page') ?? '1', 10) || 1)
  const [query, setQuery] = useState(urlQuery)
  const needle = query.trim()
  useEffect(() => {
    setQuery((current) => (current.trim() === urlQuery ? current : urlQuery))
  }, [urlQuery])

  const [listing, setListing] = useState<Listing | null>(null)
  // What 「모든 대화 삭제」 removes, regardless of search.
  const [allTotal, setAllTotal] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState<string | null>(null)
  const [reload, setReload] = useState(0)

  const [picked, setPicked] = useState<Set<string>>(new Set())
  // A phone's rows carry no checkbox, and the delete buttons stay away, until 「선택」 is pressed.
  const phone = useMediaQuery('(max-width: 40rem)')
  const [selecting, setSelecting] = useState(false)
  const boxes = !phone || selecting
  const [confirmAll, setConfirmAll] = useState(false)
  const [confirmPicked, setConfirmPicked] = useState(false)
  /** 「대화의 파일도 함께 삭제」: off unless ticked in the dialog. */
  const [withFiles, setWithFiles] = useState(false)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  const goTo = useCallback(
    (next: { q?: string; page?: number }) => {
      const q = next.q ?? urlQuery
      const p = next.page ?? page
      const out: Record<string, string> = {}
      if (q) out.q = q
      if (p > 1) out.page = String(p)
      setParams(out, { replace: next.q !== undefined })
    },
    [urlQuery, page, setParams],
  )

  // Typing settles into the address (page 1), no history entry per key.
  useEffect(() => {
    if (needle === urlQuery) return
    const timer = setTimeout(() => goTo({ q: needle, page: 1 }), 250)
    return () => clearTimeout(timer)
  }, [needle, urlQuery, goTo])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setFailed(null)
    const work = urlQuery
      ? searchApi
          .query(urlQuery, {
            scope: 'sessions', limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE, count: true,
            signal: controller.signal,
          })
          .then((found) => ({
            rows: found.sessions.map((h) => ({ id: h.id, kind: h.kind, title: h.title, updatedAt: h.updatedAt, snippet: h.snippet })),
            total: found.sessionsTotal ?? found.sessions.length,
            page,
          }))
      : historyApi.page(page, PAGE_SIZE, controller.signal).then((found) => {
          setAllTotal(found.total)
          return {
            rows: found.items.map((s) => ({ id: s.id, kind: s.kind, title: s.title, updatedAt: s.updatedAt })),
            total: found.total,
            page: found.page,
          }
        })
    work
      .then((next) => {
        setListing(next)
        // Past the end (after delete, old link): last page.
        if (next.page !== page) goTo({ page: next.page })
        const pages = Math.max(1, Math.ceil(next.total / PAGE_SIZE))
        if (urlQuery && page > pages && next.total > 0) goTo({ page: pages })
      })
      .catch((err) => {
        if (!controller.signal.aborted) setFailed(errorMessage(err, t('대화 기록을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')))
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [urlQuery, page, reload, goTo, t])

  // Total count once, when opening on a search.
  useEffect(() => {
    if (allTotal !== null || !urlQuery) return
    void historyApi.page(1, 1).then((found) => setAllTotal(found.total)).catch(() => undefined)
  }, [allTotal, urlQuery])

  const rows = listing?.rows ?? []
  const total = listing?.total ?? 0
  const allPagePicked = rows.length > 0 && rows.every((s) => picked.has(s.id))

  const toggle = (id: string) =>
    setPicked((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  const onPage = (next: number) => {
    goTo({ page: next })
    document.querySelector('[data-history-top]')?.scrollIntoView({ block: 'start' })
  }

  const removePicked = async () => {
    setBusy(true)
    setError(null)
    try {
      const count = await deleteSessions({ ids: [...picked], files: withFiles })
      setPicked(new Set())
      setDone(count)
      setAllTotal(null)
      setReload((n) => n + 1)
    } catch (err) {
      setError(errorMessage(err, t('삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  const removeAll = async () => {
    setBusy(true)
    setError(null)
    try {
      const count = await deleteSessions({ all: true, files: withFiles })
      setPicked(new Set())
      setConfirmAll(false)
      setWithFiles(false)
      setDone(count)
      setAllTotal(0)
      goTo({ page: 1 })
      setReload((n) => n + 1)
    } catch (err) {
      setError(errorMessage(err, t('삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  // Count unknown before the first listing; 「0개」 would be wrong.
  const everyone = allTotal ?? (urlQuery || !listing ? null : total)

  return (
    <>
      <TopBar left={<span className="text-base font-medium">{t('대화 기록')}</span>} />
      <PageBody>
      <h1 className="text-2xl font-semibold tracking-tight max-sm:sr-only" data-history-top="">{t('대화 기록')}</h1>
      {!!everyone && (
        <div className="mt-1 flex items-center justify-between max-sm:mt-0">
          <p className="text-base text-muted" data-history-total="">
            {t.n('대화 {n}개', everyone)}
          </p>
          <SelectToggle
            className="max-sm:-mr-2"
            pick={{ selecting, toggleSelecting: () => {
              setSelecting((on) => !on)
              setPicked(new Set())
            } }}
          />
        </div>
      )}

      {/* No conversation at all: nothing to search, pick or delete; the empty state says what to do. */}
      {!(everyone === 0 && !urlQuery && !needle) && (
      <div className="mt-5 flex flex-wrap items-center gap-2 max-sm:mt-2" data-history-tools="">
        <div className="relative min-w-0 flex-1 max-sm:basis-full">
          <Search size={14} className="absolute top-1/2 left-3 -translate-y-1/2 text-faint" />
          <Input
            aria-label={t('대화 검색')}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t('제목과 내용으로 검색')}
            className="pl-9"
          />
        </div>
        {boxes && <>
        <Button
          size={phone ? 'sm' : undefined}
          disabled={rows.length === 0}
          title={rows.length === 0 ? t('삭제할 대화가 없습니다') : undefined}
          onClick={() =>
            setPicked((prev) => {
              const next = new Set(prev)
              if (allPagePicked) rows.forEach((s) => next.delete(s.id))
              else rows.forEach((s) => next.add(s.id))
              return next
            })
          }
        >
          {allPagePicked ? t('선택 해제') : phone ? t('모두 선택') : t('이 페이지 모두 선택')}
        </Button>
        <Button
          size={phone ? 'sm' : undefined}
          variant="danger"
          disabled={busy || picked.size === 0}
          title={picked.size === 0 ? t('삭제할 대화를 먼저 선택하세요') : undefined}
          onClick={() => setConfirmPicked(true)}
        >
          <Trash2 size={14} className="max-sm:hidden" />
          {phone ? (picked.size ? t('{n}개 삭제').replace('{n}', String(picked.size)) : t('선택 삭제')) : t('선택한 {n}개 삭제').replace('{n}', String(picked.size))}
        </Button>
        <Button size={phone ? 'sm' : undefined} variant="danger" disabled={busy || !everyone} onClick={() => setConfirmAll(true)}>
          {phone ? t('전체 삭제') : t('모든 대화 삭제')}
        </Button>
        </>}
      </div>
      )}

      {done !== null && (
        <p className="mt-3 rounded-control border border-line bg-elevated px-3 py-2 text-base text-muted">
          {t.n('대화 {n}개를 삭제했습니다.', done)}
        </p>
      )}

      {failed && <ReloadNotice onRetry={() => setReload((n) => n + 1)} />}

      <div className={cn('mt-2', loading && listing && 'opacity-60')} aria-busy={loading}>
        {loading && !listing ? (
          <ListSkeleton />
        ) : rows.length === 0 && !failed ? (
          <EmptyState
            icon={<MessageSquare size={18} />}
            title={urlQuery ? t('검색 결과가 없습니다') : t('아직 대화가 없습니다')}
            action={
              urlQuery ? (
                <Button onClick={() => setQuery('')}>{t('검색 지우기')}</Button>
              ) : (
                <Button variant="primary" onClick={() => navigate('/')}>
                  <Plus size={14} />
                  {t('새 대화 시작')}
                </Button>
              )
            }
          />
        ) : (
          <div className="overflow-hidden rounded-card border border-line bg-panel">
            {rows.map((s, i) => {
              const meta = kindMeta[s.kind]
              // Newest-first; day heading where the day changes.
              const day = dayOf(s.updatedAt)
              // a search is ordered by how well it matches, so days would repeat
              const first = !urlQuery && (i === 0 || dayOf(rows[i - 1].updatedAt) !== day)
              return (
                <Fragment key={s.id}>
                  {first && (
                    <p className="border-b border-line bg-elevated/60 px-3 py-1 text-xs font-semibold text-faint">
                      {dayLabel(s.updatedAt, t)}
                    </p>
                  )}
                  <div
                    data-history-row=""
                    className="flex min-h-11 items-center gap-2 border-b border-line px-2 last:border-b-0 hover:bg-elevated"
                  >
                    {boxes && <label className="grid size-9 shrink-0 cursor-pointer place-items-center">
                      <input
                        type="checkbox"
                        aria-label={t('{title} 선택').replace('{title}', s.title || t('제목 없는 대화'))}
                        checked={picked.has(s.id)}
                        onChange={() => toggle(s.id)}
                        className="size-4 accent-[var(--accent)]"
                      />
                    </label>}
                    <button
                      className={cn('flex min-w-0 flex-1 flex-col py-2 text-left', !boxes && 'pl-2')}
                      onClick={() => navigate(`/s/${s.id}`)}
                    >
                      <span className="truncate text-base">{s.title || t('제목 없는 대화')}</span>
                      {s.snippet && s.snippet.length > 0 && (
                        <span className="truncate text-sm text-muted" data-snippet="">
                          {s.snippet.map((run, n) =>
                            run.hit ? (
                              <mark key={n} className="rounded-sm bg-accent/20 px-px text-fg">{run.text}</mark>
                            ) : (
                              <span key={n}>{run.text}</span>
                            ),
                          )}
                        </span>
                      )}
                    </button>
                    <Badge className="shrink-0 max-sm:hidden">{t(meta?.label ?? s.kind)}</Badge>
                    <span className="w-20 shrink-0 pr-1 text-right text-xs text-faint tabular-nums max-sm:w-14">
                      <RelTime iso={s.updatedAt} />
                    </span>
                  </div>
                </Fragment>
              )
            })}
          </div>
        )}
      </div>

      {listing && total > 0 && (
        <Pager
          page={listing.page}
          size={PAGE_SIZE}
          total={total}
          onPage={onPage}
          label={t('페이지 이동')}
          rangeTestId="history-range"
          rangeFormat={urlQuery ? t.n('「{q}」 검색 결과 {n}개 중 {first}–{last}', total).replace('{q}', urlQuery) : t.n('{n}개 중 {first}–{last}', total)}
          className="mt-4"
        />
      )}

      {error && !confirmAll && <p role="alert" className="mt-3 text-base text-danger">{error}</p>}

      <ConfirmDialog
        open={confirmPicked}
        onClose={() => {
          setConfirmPicked(false)
          setWithFiles(false)
        }}
        onConfirm={() => void removePicked()}
        title={t.n('대화 {n}개를 삭제할까요?', picked.size)}
        description={t('되돌릴 수 없습니다. 대화에 포함된 문서·아티팩트와 공유 링크도 삭제됩니다.')}
      >
        <DeleteFilesChoice checked={withFiles} onChange={setWithFiles} count={null} />
      </ConfirmDialog>

      <Modal
        open={confirmAll}
        onClose={() => {
          setConfirmAll(false)
          setWithFiles(false)
        }}
        title={t('모든 대화를 삭제할까요?')}
        description={t.n('대화 {n}개와 모든 메시지가 삭제됩니다.', everyone ?? total)}
      >
        <div className="flex items-start gap-2 rounded-card border border-danger/30 bg-danger/5 px-3 py-2.5 text-base text-danger">
          <TriangleAlert size={14} className="mt-0.5 shrink-0" />
          <span>
            {t('되돌릴 수 없습니다. 대화에 포함된 문서·아티팩트와 공유 링크도 삭제됩니다.')}
          </span>
        </div>
        <div className="mt-3">
          <DeleteFilesChoice checked={withFiles} onChange={setWithFiles} count={null} />
        </div>
        {error && <p className="mt-3 text-base text-danger">{error}</p>}
        <div className="mt-4 flex justify-end gap-2">
          <Button onClick={() => { setConfirmAll(false); setWithFiles(false) }}>{t('취소')}</Button>
          <Button variant="danger" disabled={busy} onClick={() => void removeAll()}>
            {busy ? t('삭제 중…') : t('모두 삭제')}
          </Button>
        </div>
      </Modal>
      </PageBody>
    </>
  )
}
