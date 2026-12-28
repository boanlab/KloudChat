import { Bot, Boxes, Download, FileText, Layers, LayoutGrid, Lock, LogIn } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { Markdown } from '@/components/chat/Markdown'
import { SectionBody } from '@/components/report/SectionBody'
import { cn } from '@/lib/utils'
import { TitleBlock } from '@/components/report/TitleBlock'
import { cleanTitleBlock, closingIndex, counterStyle, fmtClass, formatCss, sectionNumbers, shapedSection } from '@/components/report/docFormats'
import { fontFamilyFor } from '@/components/report/docType'
import { Badge, Button } from '@/components/ui'
import { useStore } from '@/store/useStore'
import { ApiError, errorMessage, sharesApi, type MessageRow, type OfficeKind, type SharedContext, type SharedPayload, type SharedSheet } from '@/lib/api'
import { saveBlob } from '@/components/artifacts/artifactExport'
import { OfficeView } from '@/components/files/OfficeView'
import { SheetTable } from '@/components/sheet/SheetTable'
import { fileStem } from '@/components/office/useOfficeDocument'
import { SharedResultCard } from '@/components/chat/ResultCard'
import { currentLang, translate } from '@/lib/i18n'
import { useT } from '@/lib/useT'
import { SlideView } from '@/components/slides/DeckPanel'
import { ArtifactPreview, MediaPanel } from '@/components/artifacts/ArtifactPanel'
import { ChartView } from '@/components/chart/ChartPanel'
import type { Artifact, ChartArtifact, DesignTokens, Slide } from '@/types'
import { usePageTitle } from '@/lib/pageTitle'

/** Starting agent, project, format; wording matches SessionPage's `StartingFrom`. */
function StartedWithPanel({ context }: { context: SharedContext }) {
  const t = useT()
  const english = currentLang() === 'en'
  const rows = [
    context.agent && {
      key: 'agent',
      icon: <Bot size={13} />,
      name: context.agent,
      label: t('이 에이전트가 답변합니다'),
    },
    context.project && {
      key: 'project',
      icon: <Boxes size={13} />,
      name: context.project,
      label: t('이 프로젝트의 지침과 자료를 함께 사용합니다'),
    },
    context.format && {
      key: 'format',
      icon: <LayoutGrid size={13} />,
      name: (english && context.format.nameEn) || context.format.name,
      label: t('아티팩트가 이 형식으로 작성됩니다'),
    },
  ].filter(Boolean) as { key: string; icon: React.ReactNode; name: string; label: string }[]

  if (!rows.length) return null

  return (
    <div className="mt-4 rounded-card border border-line bg-panel">
      <p className="border-b border-line px-3.5 py-2 text-xs font-medium tracking-wide text-faint uppercase">
        {t('이 대화에 적용된 설정')}
      </p>
      <div className="divide-y divide-line">
        {rows.map((row) => (
          <div key={row.key} className="flex items-start gap-2.5 px-3.5 py-2.5">
            <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-control bg-faint text-white">
              {row.icon}
            </span>
            <p className="min-w-0 text-base">
              <span className="font-medium">{row.name}</span>
              <span className="ml-1.5 text-sm text-faint">{row.label}</span>
            </p>
          </div>
        ))}
      </div>
    </div>
  )
}

/** Outside the app shell; the URL is the whole permission. */
export function SharedPage({ onSignIn }: { onSignIn?: () => void } = {}) {
  const t = useT()
  const { token = '' } = useParams()
  const [payload, setPayload] = useState<SharedPayload | null>(null)
  const [error, setError] = useState<'gone' | 'signin' | 'failed' | null>(null)
  // Member-only link: asked again once sign-in (or refresh cookie) lands.
  const authenticated = useStore((s) => s.authenticated)
  const [attempt, setAttempt] = useState(0)
  usePageTitle(payload?.title)

  useEffect(() => {
    let live = true
    setError(null)
    sharesApi
      .read(token)
      .then((p) => {
        if (!live) return
        setError(null)
        setPayload(p)
      })
      .catch((err) => {
        if (!live) return
        if (err instanceof ApiError && err.status === 401) setError('signin')
        else if (err instanceof ApiError && err.status === 404) setError('gone')
        else setError('failed')
      })
    return () => {
      live = false
    }
  }, [token, authenticated, attempt])

  if (error) {
    return (
      <div className="mx-auto flex min-h-dvh max-w-md flex-col justify-center px-6 text-center">
        <Lock size={22} className="mx-auto mb-3 text-faint" />
        <h1 className="text-lg font-semibold">
          {error === 'signin'
            ? t('로그인이 필요한 링크입니다')
            : error === 'failed'
              ? t('지금은 열 수 없습니다')
              : t('열 수 없는 링크입니다')}
        </h1>
        <p className="mt-1.5 text-base text-muted" data-testid="shared-error">
          {error === 'signin'
            ? t('로그인해야 볼 수 있는 자료입니다. 로그인하면 이 화면에서 바로 열립니다.')
            : error === 'failed'
              ? t('서버에 연결하지 못했거나 오류가 발생했습니다. 링크 문제가 아닐 수 있으니 잠시 뒤 다시 시도하세요.')
              : /* Expired, revoked and mistyped are not distinguished: that would confirm a link existed. */
                t('공유가 중지되었거나 주소가 올바르지 않습니다.')}
        </p>
        {error === 'failed' && (
          <Button className="mx-auto mt-4" onClick={() => setAttempt((n) => n + 1)}>
            {t('다시 시도')}
          </Button>
        )}
        {error === 'signin' && onSignIn && (
          <Button className="mx-auto mt-4" onClick={onSignIn}>
            <LogIn size={14} />
            {t('로그인')}
          </Button>
        )}
      </div>
    )
  }

  if (!payload) {
    return (
      <div className="mx-auto flex min-h-dvh max-w-md items-center justify-center text-base text-faint">
        {t('불러오는 중…')}
      </div>
    )
  }

  const turn = (m: MessageRow) => {
    const from =
      m.role === 'user' && m.startedFrom
        ? `\n\n_${t('시작 템플릿: {name}').replace('{name}', m.startedFrom.title)}_`
        : ''
    return `**${m.role === 'user' ? t('질문') : t('답변')}**${from}\n\n${m.content}`
  }
  const shared = payload.kind === 'artifact' ? null : payload.artifact
  // Each turn alone, so the producing answer carries its card.
  const conversation = payload.kind === 'artifact' ? null : (
    <div className="space-y-6">
      {payload.messages.map((m, index) => (
        <div key={m.id} className={cn(index > 0 && 'border-t border-line pt-6')}>
          <Markdown>{turn(m)}</Markdown>
          {m.role === 'assistant' && shared && (m.artifactIds?.length ?? 0) > 0 && (
            <SharedResultCard
              kind={shared.artifactKind}
              title={shared.title}
              data={shared.data}
              onOpen={() => document.getElementById('shared-result')?.scrollIntoView({ behavior: 'smooth' })}
            />
          )}
        </div>
      ))}
    </div>
  )

  const startedWith =
    payload.kind === 'artifact'
      ? null
      : (payload.startedWith ?? null)

  // Result first, then its conversation.
  const artifact = payload.kind === 'artifact' ? payload : payload.artifact

  return (
    <div className="mx-auto min-h-dvh max-w-3xl px-6 py-10">
      <header className="mb-6 border-b border-line pb-5">
        <div className="mb-2 flex items-center gap-2">
          {payload.kind === 'artifact' ? <FileText size={15} /> : <Layers size={15} />}
          <Badge>{payload.kind === 'artifact' ? t('공유된 아티팩트') : t('공유된 대화')}</Badge>
          <Badge>{t('읽기 전용')}</Badge>
        </div>
        <h1 className="text-2xl font-semibold tracking-tight">{payload.title}</h1>
        {startedWith && <StartedWithPanel context={startedWith} />}
      </header>
      {artifact ? (
        <div id="shared-result" className="scroll-mt-6">
          <SharedArtifact payload={artifact} title={payload.title} token={token} />
        </div>
      ) : conversation}
      {payload.kind !== 'artifact' && payload.artifact && (
        <section className="mt-10 border-t border-line pt-8">
          <h2 className="mb-5 text-lg font-semibold">{t('대화 기록')}</h2>
          {conversation}
        </section>
      )}
      <footer className="mt-10 border-t border-line pt-4 text-xs text-faint">
        {t('공유된 자료입니다. 원본은 공유한 사람만 수정할 수 있습니다.')}
      </footer>
    </div>
  )
}

function SharedSlide({ slide, design, index, total, title }: { slide: Slide; design?: DesignTokens | null; index: number; total: number; title: string }) {
  const ref = useRef<HTMLDivElement>(null)
  const [scale, setScale] = useState(1)
  useEffect(() => {
    const node = ref.current
    if (!node) return
    const resize = () => setScale(Math.max(0.45, node.clientWidth / 400))
    resize()
    const observer = new ResizeObserver(resize)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  return <div ref={ref} className="aspect-video w-full overflow-hidden rounded-card bg-white shadow-sm ring-1 ring-black/10"><SlideView slide={slide} scale={scale} writing={false} deckTitle={title} brand={design ?? undefined} index={index} total={total} /></div>
}

const OFFICE_KINDS: readonly string[] = ['hwp', 'docx', 'pptx']

/** Shared office document drawn read only by its editor with a download; falls back to server-read text. */
function SharedOffice({
  token, kind, title, text, format,
}: {
  token: string
  kind: OfficeKind
  title: string
  text: string
  format: string
}) {
  const t = useT()
  const [file, setFile] = useState<{ blob: Blob; bytes: ArrayBuffer } | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    sharesApi
      .document(token)
      .then(async (blob) => {
        const bytes = await blob.arrayBuffer()
        if (live) setFile({ blob, bytes })
      })
      .catch((err: unknown) => live && setFailed(errorMessage(err, t('문서를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.'))))
    return () => {
      live = false
    }
  }, [token, t])
  const name = `${fileStem(title)}.${format || kind}`
  return (
    <div className="space-y-3" data-shared-kind={kind}>
      <div className="flex justify-end">
        <Button size="sm" disabled={!file} onClick={() => file && saveBlob(file.blob, name)}>
          <Download size={14} />
          {t('내려받기')}
        </Button>
      </div>
      {file && !failed ? (
        <div className="relative h-[75vh] overflow-hidden rounded-card border border-line">
          <OfficeView
            kind={kind}
            bytes={file.bytes}
            name={name}
            onFail={() => setFailed(t('레이아웃을 표시할 수 없어 텍스트만 표시합니다.'))}
          />
        </div>
      ) : failed ? (
        <div className="rounded-card border border-line p-4">
          <p className="pb-3 text-sm text-muted" data-testid="shared-office-note">{failed}</p>
          <pre className="whitespace-pre-wrap break-words font-sans text-base text-fg">{text}</pre>
        </div>
      ) : (
        <p className="py-12 text-center text-base text-faint">{t('문서를 여는 중…')}</p>
      )}
    </div>
  )
}

/** A shared sheet drawn read only as a plain table (no editor code on a public page), with the file to download. */
function SharedSheetView({ token, title }: { token: string; title: string }) {
  const t = useT()
  const [sheet, setSheet] = useState<SharedSheet | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let live = true
    sharesApi
      .sheet(token)
      .then((got) => live && setSheet(got))
      .catch((err: unknown) => live && setFailed(errorMessage(err, t('시트를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.'))))
    return () => {
      live = false
    }
  }, [token, t])
  const download = async () => {
    setBusy(true)
    try {
      saveBlob(await sharesApi.document(token), `${fileStem(title)}.xlsx`)
    } catch (err) {
      setFailed(errorMessage(err, t('내려받지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-3" data-shared-kind="xlsx">
      <div className="flex justify-end">
        <Button size="sm" disabled={busy} onClick={() => void download()}>
          <Download size={14} />
          {t('내려받기')}
        </Button>
      </div>
      {sheet ? (
        <SheetTable sheets={sheet.sheets} truncated={sheet.truncated} />
      ) : failed ? (
        <p className="rounded-card border border-line p-4 text-sm text-muted" data-testid="shared-sheet-note">{failed}</p>
      ) : (
        <p className="py-12 text-center text-base text-faint">{t('시트를 여는 중…')}</p>
      )}
    </div>
  )
}

export function SharedArtifact({
  payload,
  title,
  token,
}: {
  payload: { data: unknown; title?: string; artifactKind?: string }
  title: string
  /** The share the payload came by: an office document's file is fetched through it. */
  token?: string
}) {
  const data = (payload.data ?? {}) as {
    sections?: { heading: string; content: string; level?: 1 | 2; format?: 'markdown' | 'html' }[]
    titleBlock?: unknown
    slides?: Slide[]
    design?: DesignTokens | null
    content?: string
    src?: string
    series?: unknown[]
  }
  const artifactTitle = payload.title || title
  // Named by the share only: an issue snapshot (no kind given) keeps its plain view.
  const kind = payload.artifactKind
  if (kind === 'xlsx' && token) return <SharedSheetView token={token} title={artifactTitle} />
  if (kind === 'xlsx') {
    return <Markdown>{`\`\`\`\n${(payload.data as { text?: string } | undefined)?.text ?? ''}\n\`\`\``}</Markdown>
  }
  if (kind && OFFICE_KINDS.includes(kind)) {
    const office = (payload.data ?? {}) as { text?: string; format?: string }
    if (token) {
      return (
        <SharedOffice token={token} kind={kind as OfficeKind} title={artifactTitle}
          text={office.text ?? ''} format={office.format ?? ''} />
      )
    }
    return <Markdown>{`\`\`\`\n${office.text ?? ''}\n\`\`\``}</Markdown>
  }
  // The in-app renderers, read-only: the same frame and sandbox as the app's own preview.
  const artifact = { ...data, id: 'shared', title: artifactTitle, version: 1, kind } as Artifact
  if ((kind === 'image' || kind === 'audio' || kind === 'video') && data.src) {
    const media = artifact as Extract<Artifact, { kind: 'image' | 'audio' | 'video' }>
    return (
      <div className="overflow-hidden rounded-card border border-line" data-shared-kind={kind}>
        <MediaPanel artifact={media} />
      </div>
    )
  }
  if (kind === 'chart' && Array.isArray(data.series)) {
    return (
      <div className="rounded-card border border-line p-4" data-shared-kind={kind}>
        <ChartView chart={artifact as ChartArtifact} />
      </div>
    )
  }
  if (kind === 'html' && data.content) {
    const deck = data.content.includes('class="slide')
    return (
      <div
        data-shared-kind={kind}
        className={cn(
          'overflow-hidden rounded-card border border-line',
          deck ? 'aspect-video w-full' : 'h-[75vh]',
        )}
      >
        <ArtifactPreview artifact={artifact} interactive />
      </div>
    )
  }
  if (data.slides) {
    return <div className="space-y-6">{data.slides.map((slide, index) => <SharedSlide key={slide.id || index} slide={slide} design={data.design} index={index} total={data.slides!.length} title={artifactTitle} />)}</div>
  }
  if (data.sections) {
    const visual = data.design?.visualStyle ?? 'editorial'
    const accent = data.design?.accent ?? '#1e3a8a'
    const block = cleanTitleBlock(data.titleBlock)
    const numbers = sectionNumbers(data.sections, block?.numbering ?? 'none')
    const closingAt = closingIndex(block, data.sections.length)
    return (
      <article className={cn('overflow-hidden rounded-card bg-white shadow-sm ring-1 ring-black/10', fmtClass(block))}>
        {block && <style>{formatCss(block)}</style>}
        <div className={visual === 'poster' ? 'px-8 py-16 text-white' : visual === 'minimal' ? 'px-8 py-12' : 'border-t-8 px-8 py-12'} style={visual === 'poster' ? { background: `linear-gradient(145deg,${accent},color-mix(in srgb,${accent} 48%,#111827))` } : visual === 'minimal' ? { background: `color-mix(in srgb,${accent} 7%,#fff)` } : { borderColor: accent }}>
          {block
            ? <TitleBlock block={block} title={artifactTitle} />
            : <h2 className={visual === 'poster' ? 'max-w-[15ch] text-4xl font-bold leading-tight' : visual === 'minimal' ? 'max-w-[22ch] text-2xl font-semibold' : 'text-3xl font-bold'}>{artifactTitle}</h2>}
        </div>
        <div className="space-y-10 px-8 py-10" style={{ fontFamily: fontFamilyFor(data.design?.font) }}>
          {data.sections.map((section, index) => (
            <section key={index} style={numbers[index].label ? counterStyle(numbers[index]) : undefined}>
              <h3 className={visual === 'poster' ? 'mb-4 text-2xl font-bold' : visual === 'minimal' ? 'mb-3 text-sm font-semibold tracking-widest text-muted' : 'mb-4 border-b pb-2 text-xl font-semibold'} style={visual === 'poster' ? { color: accent } : undefined}>{numbers[index].label && `${numbers[index].label} `}{section.heading}</h3>
              <SectionBody section={shapedSection(section, block, index === closingAt)} className={block ? 'tb-counted' : undefined} />
            </section>
          ))}
        </div>
      </article>
    )
  }
  if (data.content) return <Markdown>{`\`\`\`\n${data.content}\n\`\`\``}</Markdown>
  return <p className="text-muted">{translate(currentLang(), '이 종류의 아티팩트는 아직 공유 화면에 표시할 수 없습니다.')}</p>
}
