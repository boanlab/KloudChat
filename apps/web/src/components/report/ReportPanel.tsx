import {
  Check,
  Code2,
  Copy,
  ExternalLink,
  FileText,
  Globe2,
  ImagePlus,
  ListPlus,
  Link2,
  ListTree,
  Loader2,
  RefreshCw,
  Paperclip,
  Pencil,
  Plug,
  FileType2,
  Printer,
  Quote,
  ShieldQuestion,
  Sparkles,
  TriangleAlert,
  X,
  ChevronDown,
} from 'lucide-react'
import { docVariables, fontFamilyFor } from '@/components/report/docType'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import {
  nextMode,
  type PanelMode,
} from '@/components/artifacts/PanelControls'
import { PicturePicker } from '@/components/artifacts/PicturePicker'
import { ArtifactRibbon, RibbonGroup } from '@/components/artifacts/ArtifactRibbon'
import { usePanelNarrow } from '@/lib/usePanelNarrow'
import { Button, ConfirmDialog, Dropdown, Input, MenuItem, MenuLabel, MenuSeparator, Modal, Textarea } from '@/components/ui'
import { ApiError, artifactsApi, downloadArtifact as download, errorMessage } from '@/lib/api'
import {
  DocumentAsk,
  DocumentHeader,
  DocumentLock,
  DocumentNotice,
  DocumentReadOnlyNote,
  type DocumentNoticeKind,
} from '@/components/document/DocumentChrome'
import { fileStem, readOnlyAt } from '@/components/office/useOfficeDocument'
import { guardEdits, leaveOffice, type AskReason } from '@/lib/officeGuard'
import { useMarkUnsaved } from '@/lib/unsaved'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { mediaFailure } from '@/lib/failures'
import { changedFrom, reportToMarkdown, sameSectionsAsStored } from '@/lib/reportDoc'
import { cn, formatTokens } from '@/lib/utils'
import type { LintFinding, ReportArtifact, ReportSection, ReportTitleBlock, Source } from '@/types'
import { copyText } from '@/lib/clipboard'
import { DocumentEditor } from '@/components/report/DocumentEditor'
import { SectionBody, sectionText } from '@/components/report/SectionBody'
import { TitleBlock } from '@/components/report/TitleBlock'
import { cleanTitleBlock, closingIndex, counterStyle, fmtClass, formatCss, isAttachment, sectionNumbers, shapedSection } from '@/components/report/docFormats'
import { FactCheckResults } from '@/components/artifacts/FactCheckResults'
import { LintFindings, byWhere, fixNote } from '@/components/artifacts/LintFindings'
import { VersionHistory } from '@/components/artifacts/VersionHistory'
import { citationNumbers, numericEvidenceGaps, type ExportFormat } from '@/components/artifacts/artifactExport'
import { DownloadMenu, ReuseItems } from '@/components/artifacts/ResultActions'
import { ReadAloudButton } from '@/components/chat/ReadAloudButton'
import { reportUnits } from '@/lib/readUnits'
import { clearFollow, followSection } from '@/lib/readFollow'
import { RunStagesButton } from '@/components/artifacts/RunStages'
import { DocMarksLayer } from './DocMarks'
import { fillBlank, useDocMarks } from '@/lib/docMarks'
import { useStore } from '@/store/useStore'
import { useT, useTIn } from '@/lib/useT'
import { randomId } from '@/lib/cryptoFallback'

const DOC_LOOKS: { id: 'editorial' | 'poster' | 'minimal'; label: string; why: string }[] = [
  { id: 'editorial', label: '편집형', why: '밑줄 있는 제목, 번호 붙은 절, 뚜렷한 절 구분' },
  { id: 'poster', label: '매거진형', why: '색상 띠 표지와 강조색 절 제목' },
  { id: 'minimal', label: '미니멀', why: '먹색 제목, 회색 절 제목, 넓은 여백' },
]

/** Same nine accents as the slide picker. */
const DOC_ACCENTS: [string, string][] = [
  ['#1e3a8a', '남색'], ['#1f6feb', '파랑'], ['#0f766e', '청록'], ['#15803d', '초록'],
  ['#5b5bd6', '보라'], ['#a21caf', '자주'], ['#c2410c', '주황'], ['#b91c1c', '빨강'], ['#334155', '먹'],
]

/** Visible group label (`RibbonGroup` label is aria-only): tells look and format apart. */
function RibbonCaption({ children }: { children: ReactNode }) {
  return <span className="font-semibold text-faint">{children}</span>
}

/** Look thumbnail: first page, title, two sections. */
function DocLookSwatch({ look, accent, size = 1 }: { look: string; accent: string; size?: number }) {
  const w = 22 * size
  const h = 28 * size
  const ink = '#1a1a1a'
  const line = (top: number, width: number, height: number, color: string, left = w * 0.14) => (
    <span className="absolute" style={{ left, top, width, height, background: color }} />
  )
  return (
    <span className="relative block shrink-0 overflow-hidden rounded-[2px] bg-white ring-1 ring-black/15" style={{ width: w, height: h }} aria-hidden>
      {look === 'poster' && <span className="absolute inset-x-0 top-0" style={{ height: h * 0.3, background: accent }} />}
      {line(h * (look === 'poster' ? 0.1 : 0.12), w * 0.5, 2 * size, look === 'poster' ? '#fff' : ink)}
      {look === 'editorial' && line(h * 0.24, w * 0.72, 1 * size, accent)}
      {line(h * 0.42, w * 0.34, 1.5 * size, look === 'minimal' ? '#666' : look === 'poster' ? accent : ink)}
      {line(h * 0.52, w * 0.72, 1 * size, '#9a9a9a')}
      {line(h * 0.6, w * 0.66, 1 * size, '#9a9a9a')}
      {line(h * 0.74, w * 0.34, 1.5 * size, look === 'minimal' ? '#666' : look === 'poster' ? accent : ink)}
      {line(h * 0.84, w * 0.72, 1 * size, '#9a9a9a')}
    </span>
  )
}

/** Server appends a Markdown image line. */
function AddSectionImage({ report, settle }: { report: ReportArtifact; settle: () => Promise<boolean> }) {
  const t = useT()
  const [target, setTarget] = useState<string | null>(null)
  const [picked, setPicked] = useState<string | null>(null)
  const [caption, setCaption] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const refreshArtifact = useStore((s) => s.refreshArtifact)
  const loadArtifacts = useStore((s) => s.loadArtifacts)

  const sections = report.sections ?? []
  if (sections.length === 0) return null
  const chosen = sections.find((s) => s.id === target)

  const insert = async () => {
    if (!target || !picked) return
    setBusy(true)
    setError(null)
    try {
      if (!(await settle())) return
      await artifactsApi.addSectionImage(report.id, target, picked, caption.trim())
      await refreshArtifact(report.id)
      await loadArtifacts()
      setTarget(null)
      setPicked(null)
      setCaption('')
    } catch (err) {
      setError(errorMessage(err, t('이미지를 추가하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Dropdown
        trigger={() => (
          <Button size="sm" aria-label={t('이미지 추가')} title={t('이미지 추가')}>
            <ImagePlus size={14} />
            {t('이미지 추가')}
          </Button>
        )}
      >
        <MenuLabel>{t('어느 절에 삽입할까요?')}</MenuLabel>
        {sections.map((section, index) => (
          <MenuItem
            key={section.id}
            hint={String(index + 1)}
            onClick={() => {
              setPicked(null)
              setCaption('')
              setError(null)
              setTarget(section.id)
            }}
          >
            {section.heading || t('제목 없음')}
          </MenuItem>
        ))}
      </Dropdown>

      <Modal
        open={target !== null}
        onClose={() => setTarget(null)}
        title={t('이미지 추가: {name}').replace('{name}', chosen?.heading || t('이 절'))}
        description={t('새 이미지를 만들거나 기존 이미지를 선택하세요.')}
        footer={
          <>
            <Button onClick={() => setTarget(null)} disabled={busy}>
              {t('취소')}
            </Button>
            <Button variant="primary" onClick={() => void insert()} disabled={busy || !picked}>
              {busy ? t('추가하는 중…') : t('삽입')}
            </Button>
          </>
        }
      >
        <PicturePicker
          sessionId={report.sessionId}
          aspect="4:3"
          picked={picked}
          onPick={setPicked}
          caption={caption}
          onCaption={setCaption}
          about={chosen?.heading}
          title={report.title}
          context={chosen?.content}
          visualStyle={report.design?.visualStyle}
        />
        {error && <p className="mt-2 text-base text-danger">{error}</p>}
      </Modal>
    </>
  )
}

/** Exact heading match first, then whitespace-insensitive. */
function sectionFor(sections: ReportSection[], where: string): ReportSection | undefined {
  if (!where) return undefined
  const exact = sections.find((s) => s.heading === where)
  if (exact) return exact
  const loose = (text: string) => text.replace(/\s+/g, '')
  return sections.find((s) => loose(s.heading) === loose(where))
}

interface Picked {
  sectionId: string
  text: string
  /** Relative to the scrolling document. */
  top: number
  left: number
}

const originIcon = { web: Link2, connector: Plug, file: Paperclip }
const citationStyles: ReportArtifact['citationStyle'][] = ['APA', 'MLA', 'Chicago', 'IEEE']

/** As the exported document reads it. */
function citationText(src: Source, style: ReportArtifact['citationStyle']): string {
  const title = src.title.trim() || '제목 없음'
  const author = src.author?.trim() ?? ''
  const publisher = src.publisher?.trim() ?? ''
  const year = src.year?.trim() ?? ''
  const url = src.url?.trim() ?? ''
  if (style === 'IEEE') {
    const details = [publisher, year].filter(Boolean).join(', ')
    return `[${src.ordinal}] ${author ? `${author}, ` : ''}“${title}.”${details ? ` ${details}.` : ''}${url ? ` [온라인]. ${url}` : ''}`
  }
  if (style === 'MLA') {
    return [`${author ? `${author}.` : ''}`, `“${title}.”`, publisher, year, url]
      .filter(Boolean)
      .join(' ')
      .replace(/\.*$/, '.')
  }
  if (style === 'Chicago') {
    const details = [publisher, year].filter(Boolean).join(', ')
    return `${author ? `${author}. ` : ''}“${title}.”${details ? ` ${details}.` : ''}${url ? ` ${url}` : ''}`
  }
  return `${author ? `${author}. ` : ''}${year ? `(${year}). ` : ''}${title}${[publisher, url].filter(Boolean).length ? `. ${[publisher, url].filter(Boolean).join('. ')}` : ''}`
}

/** Sections showing this source's numbered marker. */
function citedSections(source: Source, sections: ReportSection[]): ReportSection[] {
  const marker = new RegExp(`(?:\\[|［)\\s*${source.ordinal}\\s*(?:\\]|］)`)
  return sections.filter((section) => marker.test(sectionText(section)))
}

/** Portalled to `<body>`, outside clipping containers; swapped in by `@media print`. */
function PrintDocument({ report }: { report: ReportArtifact }) {
  const t = useT()
  const block = cleanTitleBlock(report.titleBlock)
  const numbers = sectionNumbers(report.sections, block?.numbering ?? 'none', block?.lists)
  const closingAt = closingIndex(block, report.sections.length)
  return createPortal(
    <article data-print-doc lang="ko" className={fmtClass(block) || undefined}>
      {block ? (
        <>
          <style>{formatCss(block)}</style>
          <TitleBlock block={block} title={report.title} />
        </>
      ) : <h1>{report.title}</h1>}
      {report.sections.map((s, index) => (
        <section key={s.id} style={numbers[index].label ? counterStyle(numbers[index]) : undefined}>
          {/* The 개조식 붙임 closes the body: its lines carry the 붙임 label. */}
          {/* A one-section body with no heading (a 공문's items) prints no chapter title. */}
          {!isAttachment(s, block?.lists) && (s.heading || '').trim() !== '' && <h2>{numbers[index].label && `${numbers[index].label} `}{s.heading}</h2>}
          {/* no owner: printing must not store diagrams */}
          {block ? <div className="tb-counted"><SectionBody section={shapedSection(s, block, index === closingAt)} /></div> : <SectionBody section={s} />}
        </section>
      ))}
      {report.sources.length > 0 && (
        <section>
          <h2>{t('참고문헌')}</h2>
          <ol>
            {report.sources.map((src) => (
              <li key={src.id}>{citationText(src, report.citationStyle)}</li>
            ))}
          </ol>
        </section>
      )}
    </article>,
    document.body,
  )
}

function SourceList({
  sources,
  research,
  attachedNames = [],
  style,
  onStyle,
  sections,
  onJump,
  onRemove,
  saving,
}: {
  sources: Source[]
  research?: ReportArtifact['research']
  /** Attached files: the document's material. */
  attachedNames?: string[]
  style: ReportArtifact['citationStyle']
  onStyle: (style: ReportArtifact['citationStyle']) => void
  sections: ReportSection[]
  onJump: (sectionId: string) => void
  onRemove: (source: Source) => void
  saving: boolean
}) {
  const t = useT()
  const numericGaps = numericEvidenceGaps(sections)
  const researchSummary = research && (
    <div className="rounded-card border border-line bg-elevated p-3" data-testid="research-log">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-medium">{t('조사 기록')}</p>
          <p className="mt-0.5 text-xs text-muted">
            {!research.enabled
              ? t('웹 검색을 사용하지 않았습니다.')
              : research.searched
                ? t('검색어 {queries}개 · 채택 {selected}건 · 제외 {excluded}건')
                    .replace('{queries}', String(research.queries.length))
                    .replace('{selected}', String(research.selected))
                    .replace('{excluded}', String(research.excluded))
                : t('웹 검색을 요청했지만 검색 서비스를 사용할 수 없었습니다.')}
          </p>
        </div>
        {research.searched && (
          <span className="rounded-control bg-success/10 px-2 py-1 text-xs text-success">
            {t('검색 완료')}
          </span>
        )}
      </div>
      {((research.projectSelected ?? 0) > 0 || (research.projectExcluded ?? 0) > 0) && (
        <div className="mt-2 flex flex-wrap gap-2 border-t border-line pt-2 text-xs text-muted">
          <span>{t('웹 검색 {n}건').replace('{n}', String(research.webSelected ?? 0))}</span>
          <span>{t('프로젝트 자료 {n}건 사용').replace('{n}', String(research.projectSelected ?? 0))}</span>
          {(research.projectExcluded ?? 0) > 0 && (
            <span className="text-danger">
              {t('분량 초과로 {n}건 제외').replace('{n}', String(research.projectExcluded))}
            </span>
          )}
        </div>
      )}
      {research.queries.length > 0 && (
        <ol className="mt-3 space-y-1 border-t border-line pt-2">
          {research.queries.map((query, index) => (
            <li key={`${index}-${query}`} className="flex gap-2 text-sm text-fg">
              <span className="text-faint">{index + 1}</span>
              <span>{query}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
  if (sources.length === 0) {
    return (
      <div className="space-y-3">
        {researchSummary}
        <div className="rounded-card border border-dashed border-line px-4 py-8 text-center">
          {attachedNames.length > 0 ? (
            <>
              <p className="text-base text-muted">
                {t('첨부한 자료로 작성했습니다: {names}').replace('{names}', attachedNames.join(', '))}
              </p>
              <p className="mt-1 text-sm text-faint">
                {t('웹 검색으로 추가된 출처가 없습니다.')}
              </p>
            </>
          ) : (
            <>
              <p className="text-base text-muted">{t('참고한 자료가 없습니다.')}</p>
              <p className="mt-1 text-sm text-faint">
                {t('웹 검색을 켜고 다시 작성하면 출처가 여기에 표시됩니다.')}
              </p>
            </>
          )}
          {numericGaps.length > 0 && attachedNames.length === 0 && (
            <div className="mt-4 flex flex-wrap justify-center gap-2 text-sm text-danger">
              <span>
                {t('근거 표시가 필요한 수치 문장 {count}개').replace(
                  '{count}',
                  String(numericGaps.reduce((sum, gap) => sum + gap.excerpts.length, 0)),
                )}
              </span>
              {numericGaps.map((gap) => (
                <button key={gap.section.id} type="button" onClick={() => onJump(gap.section.id)} className="underline">
                  {gap.section.heading}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    )
  }
  const usedNumbers = citationNumbers(sections)
  const knownNumbers = new Set(sources.map((source) => source.ordinal))
  const unknownNumbers = usedNumbers.filter((number) => !knownNumbers.has(number))
  const usedSources = sources.filter((source) => usedNumbers.includes(source.ordinal)).length
  return (
    <div className="space-y-2">
      {researchSummary}
      <div
        className={cn(
          'rounded-card border px-3 py-2 text-sm',
          unknownNumbers.length
            ? 'border-danger/30 bg-danger/10 text-danger'
            : 'border-line bg-elevated text-muted',
        )}
      >
        <span className="font-medium">{t('인용 점검')}</span>
        <span className="ml-2">
          {t('자료 {used}/{total}개 사용')
            .replace('{used}', String(usedSources))
            .replace('{total}', String(sources.length))}
        </span>
        {unknownNumbers.length > 0 && (
          <span className="ml-2">
            {t('목록에 없는 인용: {numbers}').replace(
              '{numbers}',
              unknownNumbers.map((number) => `[${number}]`).join(', '),
            )}
          </span>
        )}
        {numericGaps.length > 0 && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-danger/20 pt-2">
            <span>
              {t('근거 표시가 필요한 수치 문장 {count}개').replace(
                '{count}',
                String(numericGaps.reduce((sum, gap) => sum + gap.excerpts.length, 0)),
              )}
            </span>
            {numericGaps.map((gap) => (
              <button
                key={gap.section.id}
                type="button"
                title={gap.excerpts.join('\n')}
                onClick={() => onJump(gap.section.id)}
                className="rounded-control bg-panel px-2 py-1 text-xs underline decoration-danger/50 underline-offset-2"
              >
                {gap.section.heading}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-faint">{t('{n}건').replace('{n}', String(sources.length))}</p>
        <Dropdown
          align="right"
          trigger={() => (
            <Button size="sm" disabled={saving} aria-label={t('인용 형식')}>
              {saving && <Loader2 size={13} className="animate-spin" />}
              {style}
            </Button>
          )}
        >
          <MenuLabel>{t('인용 형식')}</MenuLabel>
          {citationStyles.map((candidate) => (
            <MenuItem
              key={candidate}
              checked={candidate === style}
              onClick={() => onStyle(candidate)}
            >
              {candidate}
            </MenuItem>
          ))}
        </Dropdown>
      </div>
      {sources.map((src) => {
        const Icon = originIcon[src.origin]
        const used = citedSections(src, sections)
        return (
          <div key={src.id} className="rounded-card border border-line bg-panel p-3">
            <div className="flex items-start gap-2">
              <span className="mt-0.5 grid size-5 shrink-0 place-items-center rounded-control bg-accent-soft text-2xs font-semibold text-accent">
                {src.ordinal}
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-base leading-relaxed">{citationText(src, style)}</p>
                {src.quote && (
                  <p className="mt-1.5 border-l-2 border-line-strong pl-2 text-sm text-muted">
                    {src.quote}
                  </p>
                )}
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <span className="text-xs text-faint">{t('본문에서 사용')}</span>
                  {used.length > 0 ? (
                    used.map((section) => (
                      <button
                        key={section.id}
                        type="button"
                        onClick={() => onJump(section.id)}
                        className="rounded-control bg-elevated px-2 py-1 text-xs text-fg hover:bg-accent-soft hover:text-accent"
                      >
                        {section.heading}
                      </button>
                    ))
                  ) : (
                    <span className="rounded-control border border-danger/30 bg-danger/10 px-2 py-1 text-xs text-danger">
                      {t('인용되지 않음')}
                    </span>
                  )}
                </div>
                <p className="mt-1.5 flex items-center gap-1.5 text-xs text-faint">
                  <Icon size={11} />
                  {src.originLabel}
                  {src.url && (
                    <a
                      href={src.url}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center gap-0.5 text-accent hover:underline"
                    >
                      {t('원문')} <ExternalLink size={9} />
                    </a>
                  )}
                  {used.length === 0 && (
                    <button
                      type="button"
                      aria-label={t('{title} 자료 삭제').replace('{title}', src.title)}
                      onClick={() => onRemove(src)}
                      className="ml-auto rounded-control p-1 text-faint hover:bg-danger/10 hover:text-danger"
                    >
                      <X size={12} />
                    </button>
                  )}
                </p>
              </div>
            </div>
          </div>
        )
      })}
    </div>
  )
}

/** Same stored text: ids, headings, levels and bodies. */
function sameSections(a: ReportSection[], b: ReportSection[]): boolean {
  return a.length === b.length && a.every((row, at) =>
    row.id === b[at].id && row.heading === b[at].heading && (row.level ?? 1) === (b[at].level ?? 1) && row.content === b[at].content)
}

function statusIcon(status: ReportSection['status']) {
  if (status === 'done') return <Check size={12} className="text-success" />
  if (status === 'streaming') return <Loader2 size={12} className="animate-spin text-accent" />
  return <span className="block size-1.5 rounded-full bg-line-strong" />
}

/** `data` without row-level facts; `title` kept for restore. */
function documentBody(report: ReportArtifact): Record<string, unknown> {
  const body: Record<string, unknown> = { ...report }
  for (const fact of ['id', 'version', 'createdAt', 'updatedAt', 'sessionId', 'projectId', 'partial'])
    delete body[fact]
  return body
}

export function ReportPanel({
  report,
  onClose,
  onModeChange,
  onDirtyChange,
}: {
  report: ReportArtifact
  onClose?: () => void
  /** Wanted width; the host decides whether there is room. */
  onModeChange?: (mode: PanelMode) => void
  onDirtyChange?: (dirty: boolean) => void
}) {
  const t = useT()
  const tColour = useTIn('colour')
  const [activeId, setActiveId] = useState<string | null>(null)
  const [mode, setMode] = useState<PanelMode>('wide')
  // Reading: calm header; 「편집」: ribbon with editing tabs only.
  const [editMode, setEditMode] = useState(false)
  const [ribbon, setRibbon] = useState<'home' | 'insert' | 'layout' | 'review' | 'view'>('home')
  // 「Markdown 원문」: the editor's document shown as Markdown text.
  const [sourceMode, setSourceMode] = useState(false)
  // Below this width the header folds into ⋯.
  const head = usePanelNarrow<HTMLDivElement>(540)
  // A phone reads the report; the agent edits it (as in the office panels).
  const phone = useMediaQuery('(max-width: 40rem)')
  const [historyRequest, setHistoryRequest] = useState<{ nonce: number; version?: number } | null>(null)
  const [documentLayout, setDocumentLayout] = useState<'pages' | 'edit'>('pages')
  const [pageSettingsOpen, setPageSettingsOpen] = useState(false)
  const [pane, setPane] = useState<'document' | 'sources'>('document')
  const [citationSaving, setCitationSaving] = useState(false)
  const [citationError, setCitationError] = useState<string | null>(null)
  const [addingSource, setAddingSource] = useState(false)
  const [sourceDraft, setSourceDraft] = useState({ title: '', url: '', author: '', publisher: '', year: '' })
  const attachedKey = useStore((s) => {
    const session = s.sessions.find((row) => row.id === report.sessionId)
    const names = (session?.messages ?? [])
      .filter((m) => m.role === 'user')
      .flatMap((m) => (m.attachments ?? []).map((file) => file.name))
    return [...new Set(names)].join('\u0000')
  })
  const attachedNames = useMemo(() => (attachedKey ? attachedKey.split('\u0000') : []), [attachedKey])
  // Opens wide; parent starts narrow, so announced once.
  useEffect(() => {
    onModeChange?.('wide')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  // Ref only: drawer anchor.
  const panel = usePanelNarrow<HTMLDivElement>()
  const [tocOpen, setTocOpen] = useState(false)
  // Ribbon height for the drawer; wraps on a narrow panel.
  const [headerEl, setHeaderEl] = useState<HTMLElement | null>(null)
  const [headerHeight, setHeaderHeight] = useState(0)
  useEffect(() => {
    if (!headerEl) return
    const measure = () => setHeaderHeight(headerEl.offsetHeight)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(headerEl)
    return () => observer.disconnect()
  }, [headerEl])
  const [exportError, setExportError] = useState<string | null>(null)
  /** Failure shown under the ribbon, not thrown. */
  const exportAs = async (format: ExportFormat) => {
    setExportError(null)
    setSaveError(null)
    if (format !== 'pdf' && format !== 'docx' && format !== 'hwpx' && format !== 'md') return
    await afterSaving(() => download(report.id, format, report.title))
  }
  // Markdown source editor open.
  // Ribbon slot the page editor's formatting bar is portalled into.
  const [toolbarSlot, setToolbarSlot] = useState<HTMLElement | null>(null)
  const [settingsSlot, setSettingsSlot] = useState<HTMLElement | null>(null)
  // Rewrite target section, instruction, quoted passage.
  const [rewriting, setRewriting] = useState<string | null>(null)
  const [rewriteNote, setRewriteNote] = useState('')
  const [rewriteQuote, setRewriteQuote] = useState('')
  const [rewriteBusy, setRewriteBusy] = useState(false)
  const [rewriteError, setRewriteError] = useState<string | null>(null)

  const [checking, setChecking] = useState<string | null>(null)
  const [checkError, setCheckError] = useState<string | null>(null)
  const bodyCitationNumbers = citationNumbers(report.sections)
  const knownCitationNumbers = new Set(report.sources.map((source) => source.ordinal))
  const evidenceWarningCount =
    bodyCitationNumbers.filter((number) => !knownCitationNumbers.has(number)).length +
    numericEvidenceGaps(report.sections).reduce((sum, gap) => sum + gap.excerpts.length, 0)

  const chooseCitationStyle = async (style: ReportArtifact['citationStyle']) => {
    if (style === report.citationStyle || !(await savePageEdits())) return
    setCitationSaving(true)
    setCitationError(null)
    try {
      const row = await artifactsApi.update(report.id, {
        data: documentBody({ ...report, citationStyle: style }),
        summary: t('인용 형식 변경'),
        expectedVersion: report.version,
      })
      report.citationStyle = style
      report.version = row.version
      useStore.getState().noteArtifactVersion(report.id, row.version)
    } catch (err) {
      quickEditFailed(err, t('인용 형식을 변경하지 못했습니다. 잠시 뒤 다시 시도하세요.'), setCitationError)
    } finally {
      setCitationSaving(false)
    }
  }

  const saveSources = async (sources: Source[], summary: string) => {
    if (!(await savePageEdits())) return false
    setCitationSaving(true)
    setCitationError(null)
    try {
      const row = await artifactsApi.update(report.id, {
        data: documentBody({ ...report, sources }),
        summary,
        expectedVersion: report.version,
      })
      report.sources = sources
      report.version = row.version
      useStore.getState().noteArtifactVersion(report.id, row.version)
      return true
    } catch (err) {
      quickEditFailed(err, t('참고 자료를 저장하지 못했습니다. 잠시 뒤 다시 시도하세요.'), setCitationError)
      return false
    } finally {
      setCitationSaving(false)
    }
  }

  const addSource = async () => {
    const title = sourceDraft.title.trim()
    const url = sourceDraft.url.trim()
    if (!title || !/^https?:\/\//i.test(url)) return
    const ordinal = Math.max(0, ...report.sources.map((source) => source.ordinal)) + 1
    const source: Source = {
      id: `manual_${randomId()}`,
      ordinal,
      title,
      url,
      author: sourceDraft.author.trim() || undefined,
      publisher: sourceDraft.publisher.trim() || undefined,
      year: sourceDraft.year.trim() || undefined,
      origin: 'web',
      originLabel: t('직접 추가'),
    }
    if (await saveSources([...report.sources, source], t('참고 자료 추가'))) {
      setAddingSource(false)
      setSourceDraft({ title: '', url: '', author: '', publisher: '', year: '' })
    }
  }

  // Annotates the section; no version snapshot.
  const factcheckSection = async (sectionId: string) => {
    setChecking(sectionId)
    setCheckError(null)
    try {
      if (!(await savePageEdits())) return
      const row = await artifactsApi.factcheckSection(report.id, sectionId)
      const data = (row.data ?? {}) as { sections?: ReportSection[] }
      if (data.sections) report.sections = data.sections
      report.version = row.version
      useStore.getState().noteArtifactVersion(report.id, row.version)
    } catch (err) {
      setCheckError(mediaFailure(err, t('확인하지 못했습니다.'), t))
    } finally {
      setChecking(null)
    }
  }

  // As a revision request in the conversation.
  const fixClaim = async (
    section: ReportSection,
    claim: NonNullable<ReportSection['factCheck']>['claims'][number],
  ) => {
    if (!(await savePageEdits())) return
    const why =
      claim.verdict === 'unsupported'
        ? t('검색 결과로 확인되지 않았습니다')
        : t('확인하지 못했습니다')
    await useStore.getState().sendOrSay(
      report.sessionId ?? '',
      'report',
      t('"{heading}" 절의 이 대목을 고쳐 주세요. {why}: "{claim}" — {note}')
        .replace('{heading}', section.heading)
        .replace('{why}', why)
        .replace('{claim}', claim.text)
        .replace('{note}', claim.note),
    )
  }

  // Document-wide findings go to the conversation.
  const fixFinding = async (finding: LintFinding) => {
    if (!(await savePageEdits())) return
    const section = sectionFor(report.sections, finding.where)
    if (!section) {
      await send(
        report.sessionId ?? '',
        'report',
        t('보고서 전체에서 이 문제를 수정해 주세요: {message}').replace(
          '{message}',
          finding.message,
        ),
      )
      return
    }
    const row = await artifactsApi.rewriteSection(
      report.id,
      section.id,
      t('검사에서 지적된 문제를 고쳐 주세요: {message}').replace('{message}', finding.message),
    )
    const data = (row.data ?? {}) as { sections?: ReportSection[] }
    // Prop too: the artifacts screen renders a copy, not the store row.
    if (data.sections) report.sections = data.sections
    report.version = row.version
    useStore.getState().noteArtifactVersion(report.id, row.version)
  }

  // Sequential: rewrites share a version.
  const fixAllFindings = async (findings: LintFinding[]) => {
    if (!(await savePageEdits())) return
    const groups = byWhere(findings)
    const loose = groups.get('') ?? []
    const failed: string[] = []
    for (const [where, group] of groups) {
      if (!where) continue
      const section = sectionFor(report.sections, where)
      if (!section) {
        loose.push(...group)
        continue
      }
      try {
        const row = await artifactsApi.rewriteSection(
          report.id,
          section.id,
          fixNote(
            group,
            t('검사에서 지적된 문제를 고쳐 주세요: {message}'),
            t('검사에서 지적된 문제를 모두 고쳐 주세요:\n{list}'),
          ),
        )
        const data = (row.data ?? {}) as { sections?: ReportSection[] }
        if (data.sections) report.sections = data.sections
        report.version = row.version
        useStore.getState().noteArtifactVersion(report.id, row.version)
      } catch {
        failed.push(where)
      }
    }
    // Unowned findings: one message to the conversation.
    if (loose.length > 0) {
      await send(
        report.sessionId ?? '',
        'report',
        fixNote(
          loose,
          t('보고서 전체에서 이 문제를 수정해 주세요: {message}'),
          t('보고서 전체에서 이 문제들을 고쳐 주세요:\n{list}'),
        ),
      )
    }
    if (failed.length > 0) {
      throw new Error(
        t('수정하지 못한 절이 있습니다: {list}').replace('{list}', failed.join(', ')),
      )
    }
  }

  const rewriteSection = async (sectionId: string) => {
    setRewriteBusy(true)
    setRewriteError(null)
    try {
      if (!(await savePageEdits())) return
      const note = rewriteQuote
        ? t('이 부분을 고쳐 주세요: “{quote}”\n{note}')
            .replace('{quote}', rewriteQuote)
            .replace('{note}', rewriteNote)
            .trim()
        : rewriteNote
      const row = await artifactsApi.rewriteSection(report.id, sectionId, note)
      const data = (row.data ?? {}) as { sections?: ReportSection[] }
      if (data.sections) report.sections = data.sections
      report.version = row.version
      useStore.getState().noteArtifactVersion(report.id, row.version)
      setRewriting(null)
    } catch (err) {
      setRewriteError(mediaFailure(err, t('다시 작성하지 못했습니다.'), t))
    } finally {
      setRewriteBusy(false)
    }
  }
  const cycleMode = () => {
    const next = editMode && nextMode(mode) === 'narrow' ? 'wide' : nextMode(mode)
    setMode(next)
    onModeChange?.(next)
  }
  // Remounts the editor when local edits are dropped (discard, restore, reload).
  const [editorReset, setEditorReset] = useState(0)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [restructuring, setRestructuring] = useState(false)
  // A section's whole text goes with it, saved at once: asked first.
  const [removingSection, setRemovingSection] = useState<number | null>(null)
  // Sections mutate in place; structural edits need a re-render nudge.
  const [, setTick] = useState(0)
  // Locked while the model streams.
  const writing = report.sections.some((s) => s.status !== 'done')

  // `web`: app typography; `page`: template at A4 width.
  const [view, setView] = useState<'web' | 'page'>(report.templateId ? 'page' : 'web')
  // View before 「편집」, restored on leaving that tab.
  const viewBeforeEdit = useRef<'web' | 'page'>('web')
  // An older report's template still draws its page view; others the shared seed (`_document`).
  const templateId = report.templateId || '_document'
  const [templateSaving, setTemplateSaving] = useState(false)
  const [visualStyle, setVisualStyle] = useState(report.design?.visualStyle ?? 'editorial')
  const [documentAccent, setDocumentAccent] = useState(report.design?.accent ?? '#1e3a8a')
  // Design arriving after mount: stream `design` event, or saved copy replacing the draft.
  const shownStyle = report.design?.visualStyle
  const shownAccent = report.design?.accent
  useEffect(() => {
    if (shownStyle) setVisualStyle(shownStyle)
  }, [shownStyle])
  useEffect(() => {
    if (shownAccent) setDocumentAccent(shownAccent)
  }, [shownAccent])

  /** A change saved at once was refused: a newer version is offered, not overwritten. */
  const quickEditFailed = (err: unknown, fallback: string, say: (text: string) => void = setSaveError) => {
    if (err instanceof ApiError && err.status === 409) setNotice('conflict')
    else say(errorMessage(err, fallback))
  }

  // One PATCH of the whole document, refused when another version was saved meanwhile.
  const restructureSections = async (next: ReportSection[], summary: string) => {
    setRestructuring(true)
    setSaveError(null)
    try {
      const row = await artifactsApi.update(report.id, {
        data: documentBody({ ...report, sections: next }),
        summary,
        expectedVersion: report.version,
      })
      report.sections = next
      report.version = row.version
      useStore.getState().noteArtifactVersion(report.id, row.version)
      setTick((n) => n + 1)
    } catch (err) {
      quickEditFailed(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
    } finally {
      setRestructuring(false)
    }
  }

  const [docEl, setDocEl] = useState<HTMLDivElement | null>(null)
  const marks = useDocMarks(report, writing)
  // Blank filled in place, saved as an edit.
  const fillPlaceholder = async (sectionId: string, text: string, nth: number, value: string) => {
    if (!(await savePageEdits())) return false
    const at = report.sections.findIndex((s) => s.id === sectionId)
    if (at < 0) return false
    const content = fillBlank(report.sections[at].content, text, nth, value)
    if (content === null) return false
    setRestructuring(true)
    setSaveError(null)
    try {
      const next = report.sections.map((s, i) => (i === at ? { ...s, content } : s))
      const row = await artifactsApi.update(report.id, {
        data: documentBody({ ...report, sections: next }),
        summary: t('빈칸 입력: {text}').replace('{text}', text),
        expectedVersion: report.version,
      })
      report.sections = next
      report.version = row.version
      useStore.getState().noteArtifactVersion(report.id, row.version)
      setTick((n) => n + 1)
      return true
    } catch (err) {
      quickEditFailed(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
      return false
    } finally {
      setRestructuring(false)
    }
  }

  // Section changes start from the saved document: unsaved page edits are saved first, and the
  // section is found again by id.
  const indexOf = (id: string | undefined) => report.sections.findIndex((s) => s.id === id)

  const addSection = (at: number) => {
    const after = report.sections[at - 1]?.id
    return afterSaving(() => insertSection(after === undefined ? 0 : indexOf(after) + 1))
  }

  const insertSection = (at: number) => {
    const blank: ReportSection = {
      id: `s${Date.now().toString(36)}`,
      heading: t('새 절'),
      level: 1,
      status: 'done',
      content: '',
    }
    const next = [...report.sections.slice(0, at), blank, ...report.sections.slice(at)]
    return restructureSections(next, t('{n}번째에 절 추가').replace('{n}', String(at + 1)))
  }

  const moveSection = (index: number, by: -1 | 1) => {
    const id = report.sections[index]?.id
    return afterSaving(() => moveSectionAt(indexOf(id), by))
  }

  const moveSectionAt = (at: number, by: -1 | 1) => {
    const to = at + by
    if (at < 0 || to < 0 || to >= report.sections.length) return Promise.resolve()
    const next = [...report.sections]
    ;[next[at], next[to]] = [next[to], next[at]]
    return restructureSections(next, t('{n}번째 절 이동').replace('{n}', String(at + 1)))
  }

  const duplicateSection = (index: number) => {
    const id = report.sections[index]?.id
    return afterSaving(() => duplicateSectionAt(indexOf(id)))
  }

  const duplicateSectionAt = (at: number) => {
    const source = report.sections[at]
    if (!source) return Promise.resolve()
    const copy: ReportSection = {
      ...source,
      id: `s${Date.now().toString(36)}`,
      heading: t('{name} 사본').replace('{name}', source.heading || t('제목 없음')),
      // Verdicts point at the original's sentences; copy starts unchecked.
      factCheck: undefined,
    }
    const next = [
      ...report.sections.slice(0, at + 1),
      copy,
      ...report.sections.slice(at + 1),
    ]
    return restructureSections(next, t('{n}번째 절 복제').replace('{n}', String(at + 1)))
  }

  const removeSection = (index: number) => {
    const id = report.sections[index]?.id
    return afterSaving(() => removeSectionAt(indexOf(id)))
  }

  const removeSectionAt = (at: number) => {
    if (at < 0) return Promise.resolve()
    if (report.sections.length <= 1) {
      setSaveError(t('마지막 남은 절은 삭제할 수 없습니다. 보고서를 삭제하려면 파일함 › 작업 문서로 이동하세요.'))
      return Promise.resolve()
    }
    const next = report.sections.filter((_, i) => i !== at)
    return restructureSections(next, t('{n}번째 절 삭제').replace('{n}', String(at + 1)))
  }

  const chooseVisualStyle = async (next: NonNullable<ReportArtifact['design']>['visualStyle']) => {
    if (!next || next === visualStyle) return
    setTemplateSaving(true)
    setSaveError(null)
    try {
      const current = report.design
      const design = {
        accent: current?.accent ?? '#1e3a8a', ink: current?.ink ?? '#1a1a1a',
        muted: current?.muted ?? '#666666', font: current?.font ?? 'serif' as const,
        ...(current?.footer ? { footer: current.footer } : {}),
        ...(current?.logo ? { logo: current.logo } : {}), visualStyle: next,
      }
      const row = await artifactsApi.update(report.id, {
        data: documentBody({ ...report, design }), summary: t('문서 모양 변경'), expectedVersion: report.version,
      })
      report.design = design
      report.version = row.version
      useStore.getState().noteArtifactVersion(report.id, row.version)
      setVisualStyle(next)
      setView('page')
      setTick((value) => value + 1)
    } catch (err) {
      quickEditFailed(err, t('문서 모양을 변경하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
    } finally {
      setTemplateSaving(false)
    }
  }

  // The colour input reports every shade it is dragged over: shown at once, saved when it rests.
  const accentTimer = useRef<number | undefined>(undefined)
  const accentHeld = useRef<string | null>(null)
  // another report in the panel: a shade still resting belongs to the one before
  useEffect(() => () => {
    window.clearTimeout(accentTimer.current)
    accentHeld.current = null
  }, [report.id])
  const dragAccent = (accent: string) => {
    setDocumentAccent(accent)
    window.clearTimeout(accentTimer.current)
    accentHeld.current = accent
    accentTimer.current = window.setTimeout(() => {
      accentHeld.current = null
      void saveAccentRef.current(accent)
    }, 500)
  }
  const chooseDocumentAccent = async (accent: string) => {
    if (accent === (report.design?.accent ?? '#1e3a8a')) return
    setTemplateSaving(true)
    setSaveError(null)
    try {
      const current = report.design
      const design = {
        accent, ink: current?.ink ?? '#1a1a1a', muted: current?.muted ?? '#666666',
        font: current?.font ?? 'serif' as const, visualStyle,
        ...(current?.footer ? { footer: current.footer } : {}),
        ...(current?.logo ? { logo: current.logo } : {}),
      }
      const row = await artifactsApi.update(report.id, { data: documentBody({ ...report, design }), summary: t('문서 색 변경'), expectedVersion: report.version })
      report.design = design
      report.version = row.version
      useStore.getState().noteArtifactVersion(report.id, row.version)
      setDocumentAccent(accent)
      setView('page')
      setTick((value) => value + 1)
    } catch (err) {
      quickEditFailed(err, t('색을 변경하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
    } finally {
      setTemplateSaving(false)
    }
  }
  const { send } = useStore()
  // Purpose head and heading numbers, web view.
  const webBlock = cleanTitleBlock(report.titleBlock)
  const webNumbers = sectionNumbers(report.sections, webBlock?.numbering ?? 'none', webBlock?.lists)
  const webClosingAt = closingIndex(webBlock, report.sections.length)
  const [pageEdits, setPageEdits] = useState<ReportSection[] | null>(null)
  const [pageTitle, setPageTitle] = useState<string | null>(null)
  const [pageSettingsEdits, setPageSettingsEdits] = useState<ReportArtifact['pageSettings'] | null>(null)
  const [reviewCommentEdits, setReviewCommentEdits] = useState<ReportArtifact['reviewComments'] | null>(null)
  const [titleBlockEdits, setTitleBlockEdits] = useState<ReportTitleBlock | null>(null)
  const [pageSaving, setPageSaving] = useState(false)
  const hasUnsavedEdit = Boolean(pageEdits || pageTitle || pageSettingsEdits || reviewCommentEdits || titleBlockEdits)
  // Phone: read only, unless edits made at a wider width are still unsaved.
  const readOnly = readOnlyAt(phone, hasUnsavedEdit)
  useEffect(() => {
    onDirtyChange?.(hasUnsavedEdit)
    return () => onDirtyChange?.(false)
  }, [hasUnsavedEdit, onDirtyChange])
  // Unload prompt while edits are unsaved.
  const dirtyRef = useRef(false)
  dirtyRef.current = hasUnsavedEdit
  useMarkUnsaved(`report:${report.id}`, hasUnsavedEdit, () => dirtyRef.current)
  const afterSaving = async (act: () => void | Promise<void>) => {
    // a refused save says why and stops here: the stored version is not what is on screen
    if (!(await savePageEdits())) return
    await act()
  }

  /** Hand edits dropped: the editor shows the stored version again. */
  const dropEdits = () => {
    setSourceMode(false)
    setEditorReset((n) => n + 1)
    setPageEdits(null)
    setPageTitle(null)
    setPageSettingsEdits(null)
    setReviewCommentEdits(null)
    setTitleBlockEdits(null)
  }

  // Before an agent turn (`Composer`) or leaving (`leaveOffice`): unsaved hand edits saved or dropped.
  const [asking, setAsking] = useState<{ resolve: (go: boolean) => void; reason: AskReason } | null>(null)
  const saveRef = useRef<() => Promise<boolean>>(async () => true)
  const saveAccentRef = useRef<(accent: string) => Promise<void>>(async () => undefined)
  useEffect(() => {
    return guardEdits(report.sessionId, report.id, {
      dirty: () => dirtyRef.current,
      ask: (reason) => new Promise<boolean>((resolve) => setAsking({ resolve, reason })),
      save: () => saveRef.current(),
    })
  }, [report.sessionId, report.id])
  const answer = async (choice: 'save' | 'discard' | 'cancel') => {
    const ask = asking
    setAsking(null)
    if (!ask) return
    if (choice === 'cancel') return ask.resolve(false)
    if (choice === 'save') return ask.resolve(await savePageEdits())
    dirtyRef.current = false
    dropEdits()
    ask.resolve(true)
  }
  /** Closing asks first over unsaved edits (저장 / 버리기 / 취소). */
  const close = async () => {
    if (dirtyRef.current && !(await leaveOffice())) return
    if (accentHeld.current) {
      window.clearTimeout(accentTimer.current)
      await saveAccentRef.current(accentHeld.current)
    }
    onClose?.()
  }

  // The agent works on the saved document: the editor is locked meanwhile.
  const agentWorking = useStore((st) => !!report.sessionId && !!st.running[report.sessionId])
  // Newer version under unsaved edits: the editor keeps its base until a save (conflict) or a load.
  const [held, setHeld] = useState<ReportArtifact | null>(null)
  const [notice, setNotice] = useState<DocumentNoticeKind | null>(null)
  const shownBase = useRef(report)
  useEffect(() => {
    const base = shownBase.current
    if (report === base || report.version <= base.version) {
      shownBase.current = report
      return
    }
    if (dirtyRef.current) {
      setHeld((current) => current ?? base)
      setNotice('behind')
    } else shownBase.current = report
  }, [report])
  const editing = held ?? report
  /** What the page editor starts from: the document with the unsaved edits it was left with. Read
   *  when the editor is drawn (its key, the pane or the view changes), not on every keystroke. */
  const editorSeed = useMemo<ReportArtifact>(() => ({
    ...editing,
    title: pageTitle ?? editing.title,
    sections: pageEdits ?? editing.sections,
    ...(pageSettingsEdits ? { pageSettings: pageSettingsEdits } : {}),
    ...(reviewCommentEdits ? { reviewComments: reviewCommentEdits } : {}),
    ...(titleBlockEdits ? { titleBlock: titleBlockEdits } : {}),
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [editing.id, editing.version, editorReset, pane, view])
  const loadLatest = async () => {
    const fresh = await useStore.getState().refreshArtifact(report.id)
    if (!fresh) {
      setSaveError(t('최신 내용을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.'))
      return
    }
    dirtyRef.current = false
    shownBase.current = fresh as ReportArtifact
    setHeld(null)
    setNotice(null)
    dropEdits()
  }
  const downloadEdits = () => {
    const text = reportToMarkdown(pageTitle ?? editing.title, pageEdits ?? editing.sections)
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([text], { type: 'text/markdown;charset=utf-8' }))
    link.download = `${fileStem(pageTitle ?? editing.title)}.md`
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  }

  // One PATCH of the whole document: the editor's Markdown split back into sections.
  const savePageEdits = async (): Promise<boolean> => {
    if (!pageEdits && !pageTitle && !pageSettingsEdits && !reviewCommentEdits && !titleBlockEdits) return true
    setPageSaving(true)
    setSaveError(null)
    try {
      const base = held ?? report
      const sections = pageEdits ?? base.sections
      const title = pageTitle ?? base.title
      // Conditional on the editor's base version: a newer one is a conflict, never overwritten.
      const row = await artifactsApi.update(report.id, {
        data: documentBody({
          ...base, title, sections,
          ...(pageSettingsEdits ? { pageSettings: pageSettingsEdits } : {}),
          ...(reviewCommentEdits ? { reviewComments: reviewCommentEdits } : {}),
          ...(titleBlockEdits ? { titleBlock: titleBlockEdits } : {}),
        }),
        title,
        summary: t('문서 편집'),
        expectedVersion: base.version,
      })
      report.sections = sections
      report.title = title
      report.version = row.version
      useStore.getState().noteArtifactVersion(report.id, row.version)
      if (pageSettingsEdits) report.pageSettings = pageSettingsEdits
      if (reviewCommentEdits) report.reviewComments = reviewCommentEdits
      if (titleBlockEdits) report.titleBlock = titleBlockEdits
      setPageEdits(null)
      setPageTitle(null)
      setPageSettingsEdits(null)
      setReviewCommentEdits(null)
      setTitleBlockEdits(null)
      dirtyRef.current = false
      setHeld(null)
      setNotice(null)
      shownBase.current = report
      return true
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) setNotice('conflict')
      else setSaveError(errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
      return false
    } finally {
      setPageSaving(false)
    }
  }
  saveRef.current = savePageEdits
  saveAccentRef.current = (accent) => afterSaving(() => chooseDocumentAccent(accent))


  const done = report.sections.filter((s) => s.status === 'done').length

  const [picked, setPicked] = useState<Picked | null>(null)
  const docRef = useRef<HTMLDivElement>(null)
  const handleRef = useRef<HTMLDivElement>(null)

  const readSelection = (e: React.MouseEvent) => {
    // Mouseup on the handle collapses the range in Chrome; ignore it.
    if (handleRef.current?.contains(e.target as Node)) return
    const sel = window.getSelection()
    const text = sel?.toString().trim() ?? ''
    const host = docRef.current
    if (!sel || sel.rangeCount === 0 || text.length < 2 || !host) {
      setPicked(null)
      return
    }
    const range = sel.getRangeAt(0)
    // Only prose inside a section.
    const node = range.commonAncestorContainer
    const element = node.nodeType === 1 ? (node as Element) : node.parentElement
    const section = element?.closest<HTMLElement>('section[id^="sec-"]')
    if (!section || !host.contains(section)) {
      setPicked(null)
      return
    }
    const rect = range.getBoundingClientRect()
    const hostRect = host.getBoundingClientRect()
    setPicked({
      sectionId: section.id.replace(/^sec-/, ''),
      text,
      // Scroller coordinates, so the handle travels with the sentence.
      top: rect.top - hostRect.top + host.scrollTop - 40,
      left: Math.max(8, rect.left - hostRect.left),
    })
  }

  useEffect(() => {
    setPicked(null)
  }, [editMode, pane])

  const rewritePicked = () => {
    if (!picked) return
    setRewriting(picked.sectionId)
    setRewriteError(null)
    setRewriteNote('')
    setRewriteQuote(picked.text)
    setPicked(null)
    window.getSelection()?.removeAllRanges()
  }

  /** Drops local drafts after a restore; editors still hold the old text. */
  const restoredVersion = () => {
    dirtyRef.current = false
    setHeld(null)
    setNotice(null)
    shownBase.current = (useStore.getState().artifacts.find((a) => a.id === report.id) as ReportArtifact | undefined) ?? report
    setSourceMode(false)
    setEditorReset((n) => n + 1)
    setPageEdits(null)
    setPageTitle(null)
    setPageSettingsEdits(null)
    setReviewCommentEdits(null)
    setTitleBlockEdits(null)
    setSaveError(null)
  }
  const reviewLabel = evidenceWarningCount > 0
    ? t('검토 · 확인 필요 {count}').replace('{count}', String(evidenceWarningCount))
    : t('검토')
  /** 「편집」: page editor under the editing ribbon. */
  const enterEditMode = (tab: typeof ribbon = 'home') => {
    viewBeforeEdit.current = view
    setView('page')
    setDocumentLayout('edit')
    setPageSettingsOpen(false)
    setTocOpen(false)
    // An A4 sheet needs room; a narrow panel widens for the editor.
    if (mode === 'narrow') {
      setMode('wide')
      onModeChange?.('wide')
    }
    setRibbon(tab)
    setEditMode(true)
  }
  /** Back to the previous view; unsaved page edits stay. */
  const leaveEditMode = () => {
    setSourceMode(false)
    setDocumentLayout('pages')
    setPageSettingsOpen(false)
    if (ribbon === 'review') setPane('document')
    setView(viewBeforeEdit.current)
    setEditMode(false)
  }
  const showWeb = () => {
    if (editMode) {
      setSourceMode(false)
      setEditMode(false)
      setDocumentLayout('pages')
      setPageSettingsOpen(false)
    }
    if (view === 'page') {
      void afterSaving(() => {})
      setView('web')
      if (onModeChange) {
        setMode('narrow')
        onModeChange('narrow')
      }
    }
  }
  const showPage = () => {
    // From the editor (or its Markdown text) the page view is the reading one.
    if (editMode) {
      setSourceMode(false)
      setEditMode(false)
      setDocumentLayout('pages')
      setPageSettingsOpen(false)
    }
    if (view !== 'page') {
      void afterSaving(() => {})
      setView('page')
      // Page view asks for room; web view gives it back.
      if (onModeChange) {
        const wanted: PanelMode = mode === 'narrow' ? 'wide' : mode
        setMode(wanted)
        onModeChange(wanted)
      }
    }
  }
  // A result card asked for the review pane or an earlier version.
  const intent = useStore((st) => (st.artifactIntent?.artifactId === report.id ? st.artifactIntent : null))
  const clearIntent = useStore((st) => st.clearArtifactIntent)
  useEffect(() => {
    if (!intent) return
    if (intent.pane === 'review') setPane('sources')
    if (intent.version !== undefined) setHistoryRequest({ nonce: intent.nonce, version: intent.version })
    clearIntent()
  }, [intent, clearIntent])

  const scrollTo = (id: string) => {
    setActiveId(id)
    setTocOpen(false)
    document.getElementById(`sec-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  return (
    <div
      ref={panel.ref}
      className="relative flex h-full min-h-0"
      onKeyDown={(event) => {
        if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 's') return
        event.preventDefault()
        if (!hasUnsavedEdit) return
        void savePageEdits()
      }}
    >
      <Modal
        open={addingSource}
        onClose={() => setAddingSource(false)}
        title={t('참고 자료 추가')}
        description={t('실제로 확인한 원문의 정보를 입력하세요. 본문에 출처 번호를 표시하면 해당 위치와 연결됩니다.')}
        footer={
          <>
            <Button onClick={() => setAddingSource(false)} disabled={citationSaving}>{t('취소')}</Button>
            <Button
              variant="primary"
              disabled={
                citationSaving ||
                !sourceDraft.title.trim() ||
                !/^https?:\/\//i.test(sourceDraft.url.trim())
              }
              onClick={() => void addSource()}
            >
              {citationSaving ? t('저장 중…') : t('추가')}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <label className="block text-sm text-muted">
            {t('자료 제목')}
            <Input
              value={sourceDraft.title}
              onChange={(event) => setSourceDraft((draft) => ({ ...draft, title: event.target.value }))}
              placeholder={t('원문에 표시된 제목')}
              autoFocus
            />
          </label>
          <label className="block text-sm text-muted">
            {t('원문 주소')}
            <Input
              type="url"
              value={sourceDraft.url}
              onChange={(event) => setSourceDraft((draft) => ({ ...draft, url: event.target.value }))}
              placeholder="https://"
            />
          </label>
          <div className="grid gap-3 sm:grid-cols-3">
            {([
              ['author', t('저자')],
              ['publisher', t('발행처')],
              ['year', t('연도')],
            ] as const).map(([key, label]) => (
              <label key={key} className="block text-sm text-muted">
                {label}
                <Input
                  value={sourceDraft[key]}
                  onChange={(event) => setSourceDraft((draft) => ({ ...draft, [key]: event.target.value }))}
                />
              </label>
            ))}
          </div>
        </div>
      </Modal>
      {/* Mounted with the panel: `window.print()` is synchronous. */}
      <PrintDocument report={report} />
      {/* Under the ribbon, not over it: the ribbon stays usable and the drawer's head shows. */}
      {tocOpen && (
        <button
          aria-label={t('목차 닫기')}
          className="absolute inset-x-0 bottom-0 z-10 bg-black/20"
          style={{ top: headerHeight }}
          onClick={() => setTocOpen(false)}
        />
      )}

      <nav
        className={cn(
          'w-52 shrink-0 flex-col border-r border-line bg-panel',
          tocOpen ? 'absolute bottom-0 left-0 z-20 flex shadow-overlay' : 'hidden',
        )}
        style={tocOpen ? { top: headerHeight } : undefined}
      >
        <div className="border-b border-line px-3 py-2.5">
          <p className="text-xs font-semibold tracking-wide text-faint uppercase">{t('목차')}</p>
          <p className="mt-1 text-xs text-muted">
            {t('절 {done}/{total}개 · 단어 {words}개').replace('{done}', String(done)).replace('{total}', String(report.sections.length)).replace('{words}', formatTokens(report.wordCount))}
          </p>
          <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-elevated">
            <div
              className="h-full rounded-full bg-accent transition-[width] duration-500"
              style={{ width: `${(done / report.sections.length) * 100}%` }}
            />
          </div>
        </div>
        <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto p-2">
          {report.sections.map((s) => (
            <button
              key={s.id}
              onClick={() => {
                if (s.status === 'pending') return
                scrollTo(s.id)
                setTocOpen(false)
              }}
              disabled={s.status === 'pending'}
              className={cn(
                'flex w-full items-start gap-2 rounded-control px-2 py-1.5 text-left text-sm transition-colors',
                s.status === 'pending'
                  ? 'cursor-default text-faint'
                  : activeId === s.id
                    ? 'bg-elevated text-fg'
                    : 'text-muted hover:bg-elevated hover:text-fg',
                s.level === 2 && 'pl-5',
              )}
            >
              <span className="mt-1 grid size-3 shrink-0 place-items-center">
                {statusIcon(s.status)}
              </span>
              <span className="min-w-0 flex-1 truncate">{s.heading}</span>
            </button>
          ))}
        </div>
      </nav>

      <div className="flex min-w-0 flex-1 flex-col">
        <div ref={setHeaderEl}>
        <div ref={head.ref}>
        <DocumentHeader
          icon={<FileText size={15} className="shrink-0 text-accent" />}
          title={pageTitle ?? editing.title}
          version={editing.version}
          dirty={hasUnsavedEdit}
          saving={pageSaving}
          canSave={!agentWorking && !writing}
          showSave={!readOnly}
          compact={head.narrow}
          onSave={() => void savePageEdits()}
          download={
            <DownloadMenu
              artifact={report}
              compact={head.narrow}
              disabled={writing}
              take={exportAs}
              onError={setExportError}
              checksHeading={t('내보내기 전 근거 확인 {count}건').replace('{count}', String(evidenceWarningCount))}
              checks={evidenceWarningCount > 0 ? [{
                label: t('근거 먼저 확인'),
                icon: <TriangleAlert size={14} />,
                onClick: () => setPane('sources'),
              }] : []}
              extra={
                <MenuItem icon={<Printer size={14} />} onClick={() => void afterSaving(() => window.print())}>
                  {t('인쇄')}
                </MenuItem>
              }
            />
          }
          artifact={{ id: report.id, title: report.title, version: report.version }}
          historyRequest={historyRequest}
          history={{ hasUnsavedChanges: hasUnsavedEdit, currentData: report, onRestored: restoredVersion }}
          extra={
            <>
              <ReadAloudButton
                id={`artifact:${report.id}`}
                units={() => reportUnits(pageTitle ?? editing.title, pageEdits ?? editing.sections)}
                onAt={followSection}
                onEnd={clearFollow}
                compact={head.narrow}
              />
              {!head.narrow && (
                <div role="group" aria-label={t('보기 방식')} className="flex shrink-0 items-center rounded-control border border-line p-0.5">
                  <button
                    type="button"
                    aria-label={t('웹 보기')}
                    aria-pressed={view !== 'page'}
                    title={t('편집하기 쉽도록 하나로 이어진 문서로 표시합니다')}
                    onClick={showWeb}
                    className={cn('flex h-7 items-center gap-1 rounded-sm px-2 text-xs font-medium', view !== 'page' ? 'bg-elevated text-fg' : 'text-muted hover:text-fg')}
                  >
                    <Globe2 size={13} />
                    <span className="sr-only">{t('웹 보기')}</span>
                  </button>
                  <button
                    type="button"
                    aria-label={t('페이지 보기')}
                    aria-pressed={view === 'page'}
                    title={t('A4 문서로 봅니다.')}
                    onClick={showPage}
                    className={cn('flex h-7 items-center gap-1 rounded-sm px-2 text-xs font-medium', view === 'page' ? 'bg-elevated text-fg' : 'text-muted hover:text-fg')}
                  >
                    <FileType2 size={13} />
                    <span className="sr-only">{t('페이지 보기')}</span>
                  </button>
                </div>
              )}
              <Button
                size="sm"
                variant={pane === 'sources' ? 'primary' : 'ghost'}
                aria-pressed={pane === 'sources'}
                aria-label={reviewLabel}
                title={t('출처와 근거, 문서 검사, 버전 기록')}
                onClick={() => setPane((p) => (p === 'sources' ? 'document' : 'sources'))}
              >
                <ShieldQuestion size={14} className={evidenceWarningCount > 0 && pane !== 'sources' ? 'text-warn' : undefined} />
                {head.narrow ? (evidenceWarningCount > 0 ? <span className="text-2xs font-semibold text-warn">{evidenceWarningCount}</span> : null) : t('검토')}
                {!head.narrow && evidenceWarningCount > 0 && (
                  <span className="rounded-full bg-warn/15 px-1.5 text-2xs font-semibold text-warn">{evidenceWarningCount}</span>
                )}
              </Button>
              {!readOnly && (
                <Button
                  size="sm"
                  variant={editMode ? 'primary' : 'ghost'}
                  aria-pressed={editMode}
                  aria-label={t('편집')}
                  title={editMode ? t('편집을 마치고 읽기 화면으로 돌아갑니다') : t('문서에서 바로 편집합니다')}
                  disabled={writing}
                  onClick={() => (editMode ? leaveEditMode() : enterEditMode())}
                >
                  <Pencil size={13} />
                  {t('편집')}
                </Button>
              )}
            </>
          }
          more={
            <>
              {head.narrow && (
                <>
                  <MenuLabel>{t('보기 방식')}</MenuLabel>
                  <MenuItem icon={<Globe2 size={14} />} checked={view !== 'page'} onClick={showWeb}>{t('웹 보기')}</MenuItem>
                  <MenuItem icon={<FileType2 size={14} />} checked={view === 'page'} onClick={showPage}>{t('페이지 보기')}</MenuItem>
                  <MenuSeparator />
                </>
              )}
              <MenuItem icon={<ListTree size={14} />} onClick={() => setTocOpen((o) => !o)} hint={`${done}/${report.sections.length}`}>
                {t('목차')}
              </MenuItem>
              {!writing && !readOnly && (
                <MenuItem icon={<Code2 size={14} />} onClick={() => { if (!editMode) enterEditMode('view'); setSourceMode(true) }}>
                  {t('원문 편집')}
                </MenuItem>
              )}
              <ReuseItems artifact={report} />
              <MenuSeparator />
            </>
          }
          mode={mode}
          onCycle={onModeChange && !phone ? cycleMode : undefined}
          onClose={() => void close()}
        >
          {editMode && <ArtifactRibbon
            label={t('보고서 메뉴')}
            look="word"
            tabs={[
              { id: 'home', label: t('홈') }, { id: 'insert', label: t('삽입') },
              { id: 'layout', label: t('레이아웃') }, { id: 'review', label: t('검토') },
              { id: 'view', label: t('보기') },
            ] as const}
            active={ribbon}
            onChange={(tab) => {
              // The editor is where 홈, 삽입 and 보기 act; 레이아웃 may show the plain pages.
              if ((tab === 'home' || tab === 'insert' || tab === 'view') && (view !== 'page' || documentLayout !== 'edit')) {
                setView('page')
                setDocumentLayout('edit')
              }
              // A panel closes with its tab (레이아웃: page settings, 검토: source list).
              if (tab !== 'layout') setPageSettingsOpen(false)
              if (tab !== 'review' && ribbon === 'review') setPane('document')
              setExportError(null)
              setRibbon(tab)
            }}
          >
          {/* The editor's own groups for this tab (홈, 삽입, 검토 메모, 보기). */}
          {ribbon !== 'layout' && view === 'page' && documentLayout === 'edit' && (
            <div ref={setToolbarSlot} className="flex flex-wrap items-stretch divide-x divide-line/80" />
          )}
          {ribbon === 'insert' && <RibbonGroup label={t('만든 이미지')}><AddSectionImage report={report} settle={savePageEdits} /></RibbonGroup>}
          {ribbon === 'layout' && (
            <RibbonGroup label={t('모양')}>
            <Dropdown
              trigger={() => (
                <Button size="sm" disabled={templateSaving} aria-label={t('문서 모양 선택')} title={t(DOC_LOOKS.find((c) => c.id === visualStyle)?.why ?? '')}>
                  <DocLookSwatch look={visualStyle} accent={documentAccent} />
                  <RibbonCaption>{t('모양')}</RibbonCaption>
                  {t(DOC_LOOKS.find((c) => c.id === visualStyle)?.label ?? visualStyle)}
                  <ChevronDown size={13} className="text-muted" />
                </Button>
              )}
            >
              <MenuLabel>{t('문서 스타일')}</MenuLabel>
              {DOC_LOOKS.map(({ id, label, why }) => (
                <MenuItem
                  key={id}
                  icon={<DocLookSwatch look={id} accent={documentAccent} size={1.3} />}
                  checked={visualStyle === id}
                  hint={t(why)}
                  onClick={() => void afterSaving(() => chooseVisualStyle(id))}
                >
                  {t(label)}
                </MenuItem>
              ))}
            </Dropdown></RibbonGroup>
          )}
          {ribbon === 'layout' && (
            <RibbonGroup label={t('강조색')}>
            <Dropdown
              trigger={() => (
                <Button size="sm" disabled={templateSaving} aria-label={t('강조색 선택')} title={t('제목, 절 번호, 표 머리글 선, 핵심 수치에 사용하는 색')}>
                  <span className="block size-3.5 rounded-full ring-1 ring-black/10" style={{ backgroundColor: documentAccent }} />
                  <RibbonCaption>{t('강조색')}</RibbonCaption>
                  {t(DOC_ACCENTS.find(([colour]) => colour.toLowerCase() === documentAccent.toLowerCase())?.[1] ?? '사용자 지정 색')}
                  <ChevronDown size={13} className="text-muted" />
                </Button>
              )}
            >
              <MenuLabel>{t('제목, 절 번호, 표 머리글 선, 핵심 수치에 사용하는 색')}</MenuLabel>
              {DOC_ACCENTS.map(([colour, label]) => (
                <MenuItem key={colour} icon={<span className="block size-3.5 rounded-full ring-1 ring-black/10" style={{ backgroundColor: colour }} />} checked={documentAccent.toLowerCase() === colour} onClick={() => void chooseDocumentAccent(colour)}>{t(label)}</MenuItem>
              ))}
              <label className="mt-1 flex cursor-pointer items-center gap-2 border-t border-line px-3 py-2 text-sm text-fg hover:bg-elevated">
                <input type="color" value={documentAccent} onChange={(event) => dragAccent(event.target.value)} className="size-4 cursor-pointer border-0 bg-transparent p-0" aria-label={tColour('직접 설정')} />
                {tColour('직접 설정')}
              </label>
            </Dropdown></RibbonGroup>
          )}
          {ribbon === 'layout' && <RibbonGroup label={t('페이지')}><Button
            size="sm"
            variant={pageSettingsOpen ? 'primary' : 'secondary'}
            aria-label={t('페이지 설정')}
            aria-pressed={pageSettingsOpen}
            onClick={() => {
              setView('page')
              setDocumentLayout('pages')
              setPageSettingsOpen((open) => !open)
            }}
          >
            <FileType2 size={13} />{t('페이지 설정')}
          </Button></RibbonGroup>}
          {/* The page settings open inside the ribbon, not over the document. */}
          {ribbon === 'layout' && pageSettingsOpen && (
            <RibbonGroup wide label={t('페이지 설정')}>
              <div ref={setSettingsSlot} className="min-w-0 flex-1" />
            </RibbonGroup>
          )}
          {ribbon === 'review' && <RibbonGroup label={t('문서 검사')}><LintFindings
            findings={report.lint}
            artifact={report}
            onFix={fixFinding}
            onFixAll={fixAllFindings}
          /></RibbonGroup>}
          {ribbon === 'review' && <RibbonGroup label={t('근거')}><Button
            size="sm"
            aria-pressed={pane === 'sources'}
            variant={pane === 'sources' ? 'primary' : 'secondary'}
            aria-label={
              evidenceWarningCount > 0
                ? t('출처 {sources} · 확인 필요 {count}')
                    .replace('{sources}', String(report.sources.length))
                    .replace('{count}', String(evidenceWarningCount))
                : t('출처 {sources}').replace('{sources}', String(report.sources.length))
            }
            onClick={() => setPane((p) => (p === 'sources' ? 'document' : 'sources'))}
          >
            <Quote size={13} />
            {t('출처')} {report.sources.length}
            {evidenceWarningCount > 0 && (
              <span className="text-danger">
                · {t('확인 필요 {count}').replace('{count}', String(evidenceWarningCount))}
              </span>
            )}
          </Button></RibbonGroup>}
          {ribbon === 'review' && report.sessionId && <RibbonGroup label={t('단계')}><RunStagesButton sessionId={report.sessionId} /></RibbonGroup>}
          {ribbon === 'review' && <RibbonGroup label={t('버전')}><VersionHistory
            artifact={report}
            hasUnsavedChanges={hasUnsavedEdit}
            currentData={report}
            onRestored={restoredVersion}
          /></RibbonGroup>}
          </ArtifactRibbon>}
        </DocumentHeader>
        </div>
        </div>
        <DocumentNotice notice={notice} onDownloadEdits={downloadEdits} onLoadLatest={() => void loadLatest()} />
        {phone && <DocumentReadOnlyNote readOnly={readOnly} testId="report-read-only" />}

        <div
          ref={(el) => {
            docRef.current = el
            setDocEl(el)
          }}
          className="relative min-h-0 flex-1 overflow-y-auto"
          onMouseUp={readSelection}
        >
          {pane === 'document' && !sourceMode && (
            <DocMarksLayer
              root={docEl}
              marks={marks}
              scanKey={`${report.version}:${view}:${done}:${report.sections.length}`}
              canFill={view === 'web' && !writing && !restructuring}
              margin={view === 'web'}
              onFill={fillPlaceholder}
            />
          )}
          {picked && (
            <div
              ref={handleRef}
              className="animate-fade-up absolute z-30 flex items-center gap-1 rounded-card border border-line bg-panel p-1 shadow-overlay"
              style={{ top: picked.top, left: picked.left }}
              // Keeps the selection alive through the click.
              onMouseDown={(e) => e.preventDefault()}
            >
              <Button size="sm" variant="ghost" onClick={rewritePicked}>
                <Sparkles size={13} className="text-accent" />
                {t('이 부분 수정')}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                aria-label={t('선택 복사')}
                onClick={() => {
                  void copyText(picked.text)
                  setPicked(null)
                }}
              >
                <Copy size={13} />
              </Button>
            </div>
          )}
          {pane === 'sources' ? (
            <div className="mx-auto max-w-2xl px-6 py-6 max-sm:px-3">
              {/* Review tools while reading; same as 편집 › 검토. */}
              {!(editMode && ribbon === 'review') && <section aria-label={t('검토')} className="mb-6 rounded-card border border-line bg-elevated/40 p-3">
                <h2 className="mb-2 text-sm font-semibold">{t('검토')}</h2>
                <div className="flex flex-wrap items-center gap-1.5">
                  <LintFindings findings={report.lint} artifact={report} onFix={fixFinding} onFixAll={fixAllFindings} />
                  {report.sessionId && <RunStagesButton sessionId={report.sessionId} />}
                  <VersionHistory artifact={report} hasUnsavedChanges={hasUnsavedEdit} currentData={report} onRestored={restoredVersion} />
                </div>
              </section>}
              <div className="mb-3 flex items-center justify-between gap-3">
                <h2 className="text-lg font-semibold">{t('참고문헌')}</h2>
                <Button size="sm" onClick={() => setAddingSource(true)}>
                  <ListPlus size={13} />
                  {t('자료 추가')}
                </Button>
              </div>
              <SourceList
                sources={report.sources}
                research={report.research}
                attachedNames={attachedNames}
                style={report.citationStyle}
                onStyle={(style) => void chooseCitationStyle(style)}
                sections={report.sections}
                onJump={(sectionId) => {
                  setPane('document')
                  requestAnimationFrame(() => scrollTo(sectionId))
                }}
                onRemove={(source) => {
                  void saveSources(
                    report.sources.filter((candidate) => candidate.id !== source.id),
                    t('미사용 참고 자료 삭제'),
                  )
                }}
                saving={citationSaving}
              />
              {citationError && <p className="mt-3 text-sm text-danger">{citationError}</p>}
            </div>
          ) : (
          view === 'page' ? (
            <div className="relative min-h-0 min-w-0 flex-1">
              <DocumentEditor
                key={`${editing.id}-${editing.version}-${editorReset}`}
                report={editorSeed}
                templateId={templateId}
                tokens={report.design ?? null}
                editable={!writing && !agentWorking && !readOnly && !pageSaving}
                layoutMode={documentLayout}
                settingsOpen={pageSettingsOpen}
                onLayoutMode={(next) => (next === 'edit' && !editMode ? enterEditMode() : setDocumentLayout(next))}
                onWebView={() => setView('web')}
                toolbarSlot={editMode && ribbon !== 'layout' ? toolbarSlot : null}
                ribbonTab={ribbon === 'layout' ? 'home' : ribbon}
                sourceMode={sourceMode}
                onSourceMode={setSourceMode}
                settingsSlot={editMode && ribbon === 'layout' ? settingsSlot : null}
                onDirty={(sections, title, pageSettings, reviewComments, titleBlock) => {
                  // nothing to save when each part equals the stored document
                  const base = held ?? report
                  setPageEdits(sameSections(sections, base.sections) || sameSectionsAsStored(sections, base.sections) ? null : sections)
                  const retitled = changedFrom(title?.trim(), base.title.trim())
                  if (retitled !== undefined) setPageTitle(retitled)
                  const settings = changedFrom(pageSettings, base.pageSettings)
                  if (settings !== undefined) setPageSettingsEdits(settings)
                  const comments = changedFrom(reviewComments, base.reviewComments ?? [])
                  if (comments !== undefined) setReviewCommentEdits(comments)
                  const block = changedFrom(titleBlock, base.titleBlock)
                  if (block !== undefined) setTitleBlockEdits(block)
                }}
              />
              {agentWorking && <DocumentLock testId="report-agent-lock" />}
              {(saveError || exportError) && (
                <div role="alert" className="absolute inset-x-4 bottom-4 z-20 rounded-card border border-danger/30 bg-panel px-4 py-3 shadow-lg">
                  <div className="flex items-start gap-3">
                    <TriangleAlert size={15} className="mt-0.5 shrink-0 text-danger" />
                    <p className="min-w-0 flex-1 text-base leading-snug text-danger">{saveError ?? exportError}</p>
                    <button type="button" aria-label={t('닫기')} className="-my-1 shrink-0 rounded p-1 text-muted hover:bg-elevated" onClick={() => { setSaveError(null); setExportError(null) }}>
                      <X size={14} />
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : (
          <article className={cn('doc-web mx-auto max-w-2xl px-6 py-6', fmtClass(webBlock))} style={{ ...docVariables(), fontFamily: fontFamilyFor(report.design?.font) } as React.CSSProperties}>
            {webBlock ? (
              <>
                <style>{formatCss(webBlock)}</style>
                <TitleBlock block={webBlock} title={report.title} />
              </>
            ) : <h1 className="mb-6 font-semibold tracking-tight">{report.title}</h1>}
            {report.sections.map((s, sectionIndex) => (
              <section key={s.id} id={`sec-${s.id}`} className="mb-8 scroll-mt-4" style={webNumbers[sectionIndex].label ? counterStyle(webNumbers[sectionIndex]) : undefined}>
                <div className="group/sec mb-2 flex items-center gap-2">
                  <h2
                    // The 개조식 붙임's lines carry the 붙임 label; the heading stays for the menu.
                    className={cn('font-semibold', s.status === 'pending' && 'text-faint', isAttachment(s, webBlock?.lists) && 'sr-only')}
                  >
                    {webNumbers[sectionIndex].label && `${webNumbers[sectionIndex].label} `}{s.heading}
                  </h2>
                  {!editMode && !readOnly && (
                    // Opens rightward from the column's left edge; on a phone section changes go to the agent.
                    <Dropdown
                      align="left"
                      trigger={() => (
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label={t('{name} 절 편집').replace('{name}', s.heading)}
                          disabled={restructuring}
                        >
                          <ListPlus size={12} />
                          {t('절 편집')}
                        </Button>
                      )}
                    >
                      <MenuLabel>{s.heading || t('제목 없음')}</MenuLabel>
                      <MenuItem onClick={() => void addSection(sectionIndex)}>
                        {t('앞에 절 추가')}
                      </MenuItem>
                      <MenuItem onClick={() => void addSection(sectionIndex + 1)}>
                        {t('뒤에 절 추가')}
                      </MenuItem>
                      <MenuItem onClick={() => void duplicateSection(sectionIndex)}>
                        {t('이 절 복제')}
                      </MenuItem>
                      <MenuItem
                        onClick={() => void moveSection(sectionIndex, -1)}
                        disabled={sectionIndex === 0}
                      >
                        {t('위로 옮기기')}
                      </MenuItem>
                      <MenuItem
                        onClick={() => void moveSection(sectionIndex, 1)}
                        disabled={sectionIndex >= report.sections.length - 1}
                      >
                        {t('아래로 옮기기')}
                      </MenuItem>
                      <MenuItem onClick={() => setRemovingSection(sectionIndex)}>
                        {t('이 절 삭제')}
                      </MenuItem>
                      {s.status === 'done' && (
                        <>
                          <MenuLabel>{t('이 절 정보')}</MenuLabel>
                          <MenuItem
                            icon={<RefreshCw size={13} />}
                            onClick={() => {
                              setRewriting(s.id)
                              setRewriteNote('')
                              setRewriteQuote('')
                            }}
                          >
                            {t('이 절만 다시 작성')}
                          </MenuItem>
                          <MenuItem
                            icon={<ShieldQuestion size={13} />}
                            disabled={checking === s.id}
                            onClick={() => void factcheckSection(s.id)}
                          >
                            {s.factCheck ? t('다시 검토') : t('검토')}
                          </MenuItem>
                        </>
                      )}
                    </Dropdown>
                  )}
                  {checking === s.id && (
                    <Loader2 size={12} className="shrink-0 animate-spin text-muted" />
                  )}
                  {s.factCheck?.claims.some((c) => c.verdict !== 'supported') && (
                    <TriangleAlert size={12} className="shrink-0 text-warn" />
                  )}
                </div>
                {rewriting === s.id && (
                  <div className="mb-3 space-y-2 rounded-card border border-line bg-elevated p-3">
                    {rewriteQuote && (
                      <div
                        aria-label={t('수정할 부분')}
                        className="flex items-start gap-2 rounded-control border border-accent/25 bg-accent-soft/60 px-2.5 py-1.5"
                      >
                        <Quote size={12} className="mt-0.5 shrink-0 text-accent" />
                        <p className="min-w-0 flex-1 text-sm leading-relaxed text-muted">
                          {rewriteQuote.length > 220
                            ? `${rewriteQuote.slice(0, 220)}…`
                            : rewriteQuote}
                        </p>
                        <button
                          onClick={() => setRewriteQuote('')}
                          aria-label={t('선택 해제')}
                          className="shrink-0 text-faint hover:text-fg"
                        >
                          <X size={12} />
                        </button>
                      </div>
                    )}
                    <Textarea
                      rows={2}
                      autoFocus
                      value={rewriteNote}
                      onChange={(e) => setRewriteNote(e.target.value)}
                      placeholder={
                        rewriteQuote
                          ? t('이 부분을 어떻게 수정할지 입력하세요. 예: 근거를 붙여 두 문장으로')
                          : t('수정할 내용을 입력하세요. 비워 두면 처음부터 다시 작성합니다.')
                      }
                      aria-label={t('다시 작성 지침')}
                    />
                    <div className="flex items-center gap-2">
                      <Button
                        variant="primary"
                        size="sm"
                        disabled={rewriteBusy}
                        onClick={() => void rewriteSection(s.id)}
                      >
                        {rewriteBusy && <Loader2 size={13} className="animate-spin" />}
                        {t('다시 작성')}
                      </Button>
                      <Button size="sm" onClick={() => setRewriting(null)} disabled={rewriteBusy}>
                        {t('취소')}
                      </Button>
                      <span className="text-xs text-faint">
                        {t('이전 내용은 버전 기록에 남습니다.')}
                      </span>
                    </div>
                    {rewriteError && <p className="text-sm text-danger">{rewriteError}</p>}
                  </div>
                )}
                {s.status === 'pending' ? (
                  <div className="space-y-2">
                    {[100, 92, 74].map((w) => (
                      <div
                        key={w}
                        className="h-3 rounded bg-elevated"
                        style={{ width: `${w}%` }}
                      />
                    ))}
                  </div>
                ) : (
                  <>
                    <SectionBody
                      section={{ ...s, content: shapedSection(s, webBlock, sectionIndex === webClosingAt).content }}
                      owner={{ artifactId: report.id, sectionId: s.id }}
                      className={cn('report-prose', webBlock && 'tb-counted')}
                    />
                    {s.factCheck?.status === 'done' && (
                      <FactCheckResults
                        check={s.factCheck}
                        onFix={(claim) => void fixClaim(s, claim)}
                      />
                    )}
                    {checkError && checking === null && s.factCheck === undefined && (
                      <p className="mt-2 text-sm text-danger">{checkError}</p>
                    )}
                    {s.status === 'streaming' && (
                      <span className="ml-0.5 inline-block h-4 w-[2px] translate-y-0.5 animate-blink bg-accent" />
                    )}
                  </>
                )}
              </section>
            ))}
          </article>
          )
          )}
          {/* Errors the web view and the source list would otherwise swallow. */}
          {(saveError || exportError) && view !== 'page' && (
            <div role="alert" className="sticky bottom-4 z-20 mx-4 mb-4 flex items-start gap-3 rounded-card border border-danger/30 bg-panel px-4 py-3 shadow-lg">
              <TriangleAlert size={15} className="mt-0.5 shrink-0 text-danger" />
              <p className="min-w-0 flex-1 text-base leading-snug text-danger">{saveError ?? exportError}</p>
              <button type="button" aria-label={t('닫기')} className="-my-1 shrink-0 rounded p-1 text-muted hover:bg-elevated" onClick={() => { setSaveError(null); setExportError(null) }}>
                <X size={14} />
              </button>
            </div>
          )}
        </div>
      </div>
      <ConfirmDialog
        open={removingSection !== null}
        onClose={() => setRemovingSection(null)}
        title={t('이 절 삭제')}
        description={t('보고서에서 이 절과 내용을 삭제합니다: {name}. 삭제하기 전 내용은 버전 기록에서 복원할 수 있습니다.').replace(
          '{name}',
          (removingSection !== null && report.sections[removingSection]?.heading) || t('제목 없음'),
        )}
        confirmLabel={t('삭제')}
        onConfirm={() => removingSection !== null && void removeSection(removingSection)}
      />
      <DocumentAsk reason={asking?.reason ?? null} onAnswer={(choice) => void answer(choice)} />
    </div>
  )
}
