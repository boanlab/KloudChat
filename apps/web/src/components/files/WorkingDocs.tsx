import { Download, FilePenLine, FileStack, FileText, Loader2, MessageSquare, MoreHorizontal, Pencil, Presentation, Table2, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ReuseItems } from '@/components/artifacts/ResultActions'
import { Badge, Button, Card, ConfirmDialog, Dropdown, EmptyState, Input, Modal, ReloadNotice } from '@/components/ui'
import { BulkBar, PickBox, SelectToggle, useBulkSelect } from '@/components/ui/BulkSelect'
import { RowActions } from '@/components/ui/RowActions'
import { RelTime } from '@/components/ui/RelTime'
import { ListPager } from '@/components/ui/ListPager'
import { ListSkeleton } from '@/components/ui/Skeleton'
import { artifactsApi, errorMessage, workingDocsApi, type WorkingDocRow, type WorkingKind, type WorkingSort } from '@/lib/api'
import { ColumnHeader, PhoneSort, useUrlSort, type SortField } from './ListSort'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { useT } from '@/lib/useT'
import { cn } from '@/lib/utils'
import { useStore } from '@/store/useStore'
import type { Artifact } from '@/types'
import { WORKING_KINDS, useWorkingDocs } from './useWorkingDocs'

const KIND_LABEL: Record<WorkingKind, string> = {
  hwp: '한글 문서',
  docx: 'Word 문서',
  pptx: 'PowerPoint 문서',
  xlsx: 'Excel 문서',
  report: '웹 보고서',
  deck: '웹 슬라이드',
}

/** 「작업 문서」's sortable columns; the newest edit first by default. */
const SORT_FIELDS: SortField<WorkingSort>[] = [
  { id: 'title', label: '제목', first: 'asc' },
  { id: 'kind', label: '형식', first: 'asc' },
  { id: 'version', label: '버전 수', first: 'desc' },
  { id: 'updated', label: '마지막 수정', first: 'desc' },
]

/** The grid on a wide screen: pick, title, format, versions, last edit, controls. */
const GRID = 'sm:grid sm:grid-cols-[1.75rem_minmax(0,1fr)_8.5rem_4rem_8rem_13.5rem] sm:items-center sm:gap-x-3'

function KindGlyph({ kind }: { kind: WorkingKind }) {
  const Icon = kind === 'pptx' || kind === 'deck' ? Presentation : kind === 'xlsx' ? Table2 : FileText
  return <Icon size={16} className="shrink-0 text-accent" aria-hidden />
}

/** Opens a document where it is edited from chat: beside its conversation; an office file with
 *  none joins a new chat, a web report or web slides with none opens in its panel here. */
function useOpenInEditor() {
  const navigate = useNavigate()
  const newSession = useStore((s) => s.newSession)
  const renameSession = useStore((s) => s.renameSession)
  const ensureSession = useStore((s) => s.ensureSession)
  const refreshArtifact = useStore((s) => s.refreshArtifact)
  return async (row: WorkingDocRow) => {
    if (row.sessionId) {
      navigate(`/s/${row.sessionId}?artifact=${row.id}`)
      return
    }
    if (row.kind === 'report' || row.kind === 'deck') {
      navigate(`/files?tab=working&doc=${row.id}`)
      return
    }
    const fresh = await newSession('chat', { projectId: row.projectId })
    await renameSession(fresh, row.title)
    const sessionId = await ensureSession(fresh)
    await artifactsApi.attachDocument(row.kind, row.id, sessionId)
    await refreshArtifact(row.id)
    navigate(`/s/${sessionId}?artifact=${row.id}`)
  }
}

/** Where a document belongs: its project and its conversation, or neither. */
function DocPlace({ row }: { row: WorkingDocRow }) {
  const t = useT()
  return (
    <>
      {row.projectId && row.projectName && (
        <Link to={`/projects/${row.projectId}`} className="inline-block max-w-full truncate align-middle leading-6 hover:text-fg hover:underline">
          {row.projectEmoji} {row.projectName}
        </Link>
      )}
      {row.sessionId ? (
        (row.sessionTitle || '') !== row.title && (
        <Link to={`/s/${row.sessionId}`} className="inline-block max-w-full truncate align-middle leading-6 hover:text-fg hover:underline">
          {row.sessionTitle || t('제목 없는 대화')}
        </Link>
        )
      ) : (
        <span className="truncate">{t('대화 없음')}</span>
      )}
    </>
  )
}

/** 「작업 문서」: one row per HWP, Word, PowerPoint, web report or web slide document, newest edit first. */
export function WorkingDocs({ query, onCount }: { query: string; onCount: (n: number) => void }) {
  const t = useT()
  const navigate = useNavigate()
  const [kind, setKind] = useState<WorkingKind | null>(null)
  const sort = useUrlSort(SORT_FIELDS, { field: 'updated', dir: 'desc' })
  const docs = useWorkingDocs(true, kind, query, sort.field, sort.dir)
  const pick = useBulkSelect(docs.rows)
  const phone = useMediaQuery('(max-width: 40rem)')
  const openInEditor = useOpenInEditor()
  const [opening, setOpening] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<WorkingDocRow | null>(null)
  const [name, setName] = useState('')
  const [saving, setSaving] = useState(false)
  const [confirming, setConfirming] = useState<WorkingDocRow | null>(null)

  const all = docs.all
  useEffect(() => {
    if (all !== null) onCount(all)
  }, [all, onCount])

  const open = async (row: WorkingDocRow) => {
    setError(null)
    setOpening(row.id)
    try {
      await openInEditor(row)
    } catch (err) {
      setError(errorMessage(err, t('편집기에서 열지 못했습니다. 잠시 뒤 다시 시도하세요.')))
      setOpening(null)
    }
  }

  // Keeps the store's copy in step.
  const forget = (ids: string[]) =>
    useStore.setState((s) => ({ artifacts: s.artifacts.filter((a) => !ids.includes(a.id)) }))

  const remove = async (ids: string[]) => {
    setError(null)
    try {
      if (ids.length === 1) await artifactsApi.remove(ids[0])
      else await artifactsApi.removeMany(ids)
      docs.removeRows(ids)
      forget(ids)
    } catch (err) {
      setError(errorMessage(err, t('삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
      void docs.load()
    }
  }

  const rename = async () => {
    const row = renaming
    const title = name.trim()
    if (!row || !title) return
    setSaving(true)
    setError(null)
    try {
      const saved = await artifactsApi.update(row.id, { title })
      docs.updateRow({ ...row, title: saved.title, updatedAt: saved.updatedAt })
      useStore.setState((s) => ({
        artifacts: s.artifacts.map((a) => (a.id === row.id ? { ...a, title: saved.title } : a)),
      }))
      setRenaming(null)
    } catch (err) {
      setError(errorMessage(err, t('이름을 바꾸지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setSaving(false)
    }
  }

  const count = (k: WorkingKind) => docs.counts?.[k]
  const shown = docs.rows

  return (
    <div data-testid="working-docs">
      {/* A phone puts the order under the format chips, so the chips keep the row's width. */}
      <div className="mt-3 flex flex-col gap-2">
        <div className="flex min-w-0 gap-1.5 max-sm:-mx-4 max-sm:overflow-x-auto max-sm:px-4 max-sm:[scrollbar-width:none] sm:flex-wrap" role="group" aria-label={t('형식')}>
          {[{ kind: null, label: '모든 형식' }, ...WORKING_KINDS.map((k) => ({ kind: k.kind, label: KIND_LABEL[k.kind] }))].map((row) => (
            <button
              key={row.kind ?? 'all'}
              type="button"
              aria-pressed={kind === row.kind}
              onClick={() => {
                setKind(row.kind)
                pick.clear()
              }}
              className={cn(
                'h-8 shrink-0 rounded-full border px-3 text-sm whitespace-nowrap transition-colors',
                kind === row.kind
                  ? 'border-accent bg-accent-soft text-accent'
                  : 'border-line text-muted hover:bg-elevated hover:text-fg',
              )}
            >
              {t(row.label)}
              {row.kind && count(row.kind) !== undefined && (
                <span className="ml-1 tabular-nums text-faint">{count(row.kind)}</span>
              )}
            </button>
          ))}
        </div>
        <PhoneSort fields={SORT_FIELDS} sort={sort} onSort={sort.set} trailing={<SelectToggle pick={pick} />} />
      </div>
      {docs.failed && <ReloadNotice onRetry={() => void docs.load()} />}
      {error && <p role="alert" className="pt-3 text-base text-danger">{error}</p>}
      <div className="pt-4">
        {docs.loading ? (
          <ListSkeleton />
        ) : docs.failed ? null : shown.length === 0 ? (
          <EmptyState
            icon={<FileStack size={18} />}
            title={query.trim() || kind ? t('일치하는 문서가 없습니다') : t('작업 문서가 없습니다')}
            description={
              query.trim() || kind
                ? t('제목의 다른 단어나 다른 형식으로 검색하세요.')
                : t('형식에 관계없이 모든 보고서와 슬라이드가 표시됩니다.')
            }
          />
        ) : (
          <>
            <BulkBar
              count={pick.count}
              allPicked={pick.allPicked}
              onToggleAll={pick.toggleAll}
              onClear={pick.clear}
              title={t('문서')}
              note={t('버전 기록도 함께 삭제됩니다.')}
              onDelete={async () => {
                await remove(pick.ids)
                pick.clear()
              }}
            />
            <Card role="table" aria-label={t('작업 문서')} className="px-3 py-1">
              <div role="row" className={cn('hidden border-b border-line px-1 py-1.5 text-xs text-muted', GRID)}>
                <div role="columnheader"><span className="sr-only">{t('선택')}</span></div>
                {SORT_FIELDS.map((field) => (
                  <ColumnHeader key={field.id} field={field} sort={sort} onSort={sort.click} align={field.id === 'version' ? 'right' : 'left'} />
                ))}
                <div role="columnheader"><span className="sr-only">{t('동작')}</span></div>
              </div>
              {shown.map((row) => (
                // A phone moves the controls under the title, so the title keeps the row's width.
                <div
                  key={row.id}
                  data-testid="working-doc-row"
                  data-kind={row.kind}
                  role="row"
                  className={cn('flex flex-wrap items-center gap-x-2 border-b border-line px-1 py-2 last:border-b-0 sm:flex-nowrap', GRID)}
                >
                  <div role="cell" className={cn('flex items-center', !pick.boxes && 'sr-only')}>
                    {pick.boxes && <PickBox
                      checked={pick.picked.has(row.id)}
                      onChange={() => pick.toggle(row.id)}
                      label={t('{name} 선택').replace('{name}', row.title)}
                    />}
                  </div>
                  <div role="cell" className="flex min-w-0 flex-1 items-center gap-2">
                  <KindGlyph kind={row.kind} />
                  <div className="min-w-0 flex-1">
                    <button
                      type="button"
                      data-testid="working-doc-open"
                      onClick={() => void open(row)}
                      disabled={opening === row.id}
                      className="block min-h-6 max-w-full truncate text-left text-base font-medium hover:underline max-sm:line-clamp-2 max-sm:whitespace-normal max-sm:[overflow-wrap:anywhere]"
                      title={row.title}
                    >
                      {row.title || t('제목 없는 문서')}
                    </button>
                    <p className="flex min-w-0 flex-wrap items-center gap-x-2 text-xs text-faint">
                      {/* a wide screen has these in their own columns */}
                      <span className="sm:hidden"><Badge>{t(KIND_LABEL[row.kind])}</Badge></span>
                      <span className="sm:hidden" title={t.n('버전 {n}개', row.version)}>v{row.version}</span>
                      <span className="sm:hidden"><RelTime iso={row.updatedAt} /></span>
                      <DocPlace row={row} />
                    </p>
                  </div>
                  </div>
                  <div role="cell" className="max-sm:hidden"><Badge>{t(KIND_LABEL[row.kind])}</Badge></div>
                  <div role="cell" className="text-right text-sm tabular-nums text-muted max-sm:hidden" title={t.n('버전 {n}개', row.version)}>
                    v{row.version}
                  </div>
                  <div role="cell" className="text-sm text-muted max-sm:hidden"><RelTime iso={row.updatedAt} /></div>
                  <div role="cell" className="flex shrink-0 items-center justify-end">
                    <RowActions name={row.title || t('제목 없는 문서')} picking={pick.selecting}>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('{name} 편집기에서 열기').replace('{name}', row.title)}
                      title={t('편집기에서 열기')}
                      disabled={opening === row.id}
                      onClick={() => void open(row)}
                    >
                      {opening === row.id ? <Loader2 size={14} className="animate-spin" /> : <FilePenLine size={14} />}
                    </Button>
                    {row.sessionId ? (
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={t('{name} 대화로 이동').replace('{name}', row.title)}
                        title={t('대화로 이동')}
                        onClick={() => navigate(`/s/${row.sessionId}`)}
                      >
                        <MessageSquare size={14} />
                      </Button>
                    ) : (
                      <span className="size-8 shrink-0 max-sm:hidden" aria-hidden />
                    )}
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('{name} 내려받기').replace('{name}', row.title)}
                      title={t('내려받기')}
                      onClick={() => void workingDocsApi.download(row).catch((err) => setError(errorMessage(err, t('내려받지 못했습니다. 잠시 뒤 다시 시도하세요.'))))}
                    >
                      <Download size={14} />
                    </Button>
                    {(row.kind === 'report' || row.kind === 'deck') ? (phone ? <ReuseItems artifact={row as unknown as Artifact} /> :
                      <Dropdown
                        align="right"
                        trigger={() => (
                          <Button variant="ghost" size="icon" aria-label={t('{name} 더보기').replace('{name}', row.title)} title={t('더보기')}>
                            <MoreHorizontal size={14} />
                          </Button>
                        )}
                      >
                        <ReuseItems artifact={row as unknown as Artifact} />
                      </Dropdown>
                    ) : (
                      // Placeholder keeping icon columns aligned.
                      <span className="size-8 shrink-0 max-sm:hidden" aria-hidden />
                    )}
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('{name} 이름 바꾸기').replace('{name}', row.title)}
                      title={t('이름 바꾸기')}
                      onClick={() => {
                        setName(row.title)
                        setRenaming(row)
                      }}
                    >
                      <Pencil size={14} />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('{name} 삭제').replace('{name}', row.title)}
                      title={t('삭제')}
                      onClick={() => setConfirming(row)}
                    >
                      <Trash2 size={14} />
                    </Button>
                    </RowActions>
                  </div>
                </div>
              ))}
            </Card>
            <ListPager paging={docs.paging} total={docs.total} label={t('작업 문서 페이지')} />
          </>
        )}
      </div>
      <Modal
        open={!!renaming}
        onClose={() => setRenaming(null)}
        title={t('이름 바꾸기')}
        footer={
          <>
            <Button variant="ghost" onClick={() => setRenaming(null)}>{t('취소')}</Button>
            <Button variant="primary" disabled={saving || !name.trim()} onClick={() => void rename()}>
              {t('저장')}
            </Button>
          </>
        }
      >
        <form
          onSubmit={(e) => {
            e.preventDefault()
            void rename()
          }}
        >
          <Input
            value={name}
            maxLength={200}
            autoFocus
            aria-label={t('문서 이름')}
            onChange={(e) => setName(e.target.value)}
          />
        </form>
      </Modal>
      <ConfirmDialog
        open={!!confirming}
        onClose={() => setConfirming(null)}
        onConfirm={() => confirming && void remove([confirming.id])}
        title={t('{name} 삭제').replace('{name}', confirming?.title ?? '')}
        description={t('되돌릴 수 없습니다. 버전 기록도 함께 삭제됩니다.')}
      />
    </div>
  )
}
