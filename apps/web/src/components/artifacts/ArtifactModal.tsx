import { FilePenLine, Loader2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArtifactPreview, CodePanel, MediaPanel, WaitingArtifact, useWholeArtifact } from '@/components/artifacts/ArtifactPanel'
import { PanelControls, nextMode, type PanelMode } from '@/components/artifacts/PanelControls'
import { ChartPanel } from '@/components/chart/ChartPanel'
import { OfficeView } from '@/components/files/OfficeView'
import { WebDocumentAsFile } from '@/components/artifacts/WebDocumentAsFile'
import { Button, LoadingState, Modal } from '@/components/ui'
import { artifactsApi, errorMessage, type OfficeKind } from '@/lib/api'
import { leaveOffice, officeDirty } from '@/lib/officeGuard'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'
import type { Artifact, ArtifactKind } from '@/types'

/** A kind's name, as a card or a modal says it. */
const KIND_LABEL: Record<ArtifactKind, string> = {
  report: '보고서',
  deck: '슬라이드',
  chart: '차트',
  image: '이미지',
  audio: '오디오',
  video: '동영상',
  code: '코드',
  html: 'HTML',
  hwp: '한글 문서',
  docx: 'Word 문서',
  pptx: 'PowerPoint 문서',
  xlsx: 'Excel 문서',
}

const isOffice = (artifact: Artifact): artifact is Extract<Artifact, { kind: OfficeKind }> =>
  artifact.kind === 'hwp' || artifact.kind === 'docx' || artifact.kind === 'pptx'

/** Office document (HWP, Word, PowerPoint) read only, with 「편집기에서 열기」. */
function OfficeArtifactView({ artifact }: { artifact: Extract<Artifact, { kind: OfficeKind }> }) {
  const t = useT()
  const navigate = useNavigate()
  const newSession = useStore((s) => s.newSession)
  const ensureSession = useStore((s) => s.ensureSession)
  const refreshArtifact = useStore((s) => s.refreshArtifact)
  const [bytes, setBytes] = useState<ArrayBuffer | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const [opening, setOpening] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const { kind, id, version } = artifact
  useEffect(() => {
    let live = true
    artifactsApi
      .documentFile(kind, id)
      .then((file) => live && setBytes(file.bytes))
      .catch((err: unknown) => live && setFailed(errorMessage(err, t('문서를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.'))))
    return () => {
      live = false
    }
  }, [kind, id, version, t])

  const openInEditor = async () => {
    setOpening(true)
    setError(null)
    try {
      let sessionId = artifact.sessionId
      if (!sessionId) {
        // no conversation: a new chat to edit it beside, which it joins
        sessionId = await ensureSession(await newSession('chat', { projectId: artifact.projectId }))
        await artifactsApi.attachDocument(kind, id, sessionId)
        await refreshArtifact(id)
      }
      navigate(`/s/${sessionId}?artifact=${id}`)
    } catch (err) {
      setError(errorMessage(err, t('편집기에서 열지 못했습니다. 잠시 뒤 다시 시도하세요.')))
      setOpening(false)
    }
  }

  const text = artifact.text ?? ''
  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
        <p className="min-w-0 flex-1 text-sm text-muted">
          {error ?? (artifact.sessionId
            ? t('편집을 시작하면 이 문서를 만든 대화의 편집기에서 열립니다.')
            : t('이 문서를 만든 대화가 없어 새 대화의 편집기에서 열립니다.'))}
        </p>
        <Button size="sm" variant="primary" disabled={opening} onClick={() => void openInEditor()}>
          {opening ? <Loader2 size={14} className="animate-spin" /> : <FilePenLine size={14} />}
          {t('편집기에서 열기')}
        </Button>
      </div>
      <div className="relative min-h-0 flex-1 bg-elevated">
        {failed ? (
          <div className="absolute inset-0 overflow-auto p-4">
            <p className="pb-3 text-sm text-muted">{failed}</p>
            <pre className="whitespace-pre-wrap break-words font-sans text-base text-fg">{text}</pre>
          </div>
        ) : bytes ? (
          <OfficeView
            key={version}
            kind={kind}
            bytes={bytes}
            name={artifact.title}
            onFail={() => setFailed(t('레이아웃을 표시할 수 없어 텍스트만 표시합니다.'))}
          />
        ) : (
          <LoadingState />
        )}
      </div>
    </div>
  )
}

/** One artifact in a modal: HTML, code, chart, diagram, an office file, or a web report/slides
 *  shown as the file it becomes. `id` null: closed. */
export function ArtifactModal({ id, onClose }: { id: string | null; onClose: () => void }) {
  const t = useT()
  const artifacts = useStore((s) => s.artifacts)
  const refreshArtifact = useStore((s) => s.refreshArtifact)
  const [mode, setMode] = useState<PanelMode>('wide')

  // a listing copy may be stale or trimmed: the whole one on open
  useEffect(() => {
    if (id) void refreshArtifact(id)
  }, [id, refreshArtifact])
  const { artifact: whole, waiting } = useWholeArtifact(id ? artifacts.find((a) => a.id === id) : undefined)
  const preview = whole ?? null
  // a web report or deck shown as the file it was turned into (`WebDocumentAsFile`)
  const [asFile, setAsFile] = useState<{ from: string; file: Artifact } | null>(null)
  const file = asFile && asFile.from === id ? asFile.file : null
  // the store's list was reloaded without it meanwhile: fetched and joined again
  const held = !!preview
  useEffect(() => {
    if (id && !held) void refreshArtifact(id)
  }, [id, held, refreshArtifact])
  const close = () => {
    setMode('wide')
    onClose()
  }
  // a document on the shared unsaved guard (office files) asks its own 저장 / 버리기 / 취소
  const requestClose = () => {
    if (officeDirty()) {
      void leaveOffice().then((go) => go && close())
      return
    }
    close()
  }

  return (
    <>
      <Modal
        open={!!preview}
        onClose={requestClose}
        title={preview?.title ?? ''}
        description={preview ? `${t(KIND_LABEL[preview.kind])} · v${preview.version}` : undefined}
        width={mode === 'narrow' ? 'max-w-4xl' : 'max-w-7xl'}
      >
        {preview && (
          <div className="flex h-[64vh] flex-col overflow-hidden rounded-card border border-line">
            {/* Report, deck, chart and HTML panels carry their own width control. */}
            {!(preview.kind === 'chart' || preview.kind === 'html') && (
              <header className="flex shrink-0 justify-end border-b border-line px-2 py-1.5">
                <PanelControls mode={mode} onCycle={() => setMode(nextMode(mode))} />
              </header>
            )}
            <div className="min-h-0 flex-1 overflow-hidden">
              {waiting ? (
                <WaitingArtifact artifact={preview} failed={waiting === 'failed'} onClose={close} />
              ) : preview.kind === 'report' || preview.kind === 'deck' ? (
                file && isOffice(file) ? (
                  <OfficeArtifactView artifact={file} />
                ) : (
                  <WebDocumentAsFile
                    key={preview.id}
                    artifact={preview}
                    onFile={(made) => setAsFile({ from: preview.id, file: made })}
                  />
                )
              ) : preview.kind === 'chart' ? (
                <ChartPanel chart={preview} onModeChange={setMode} />
              ) : preview.kind === 'image' || preview.kind === 'audio' || preview.kind === 'video' ? (
                <MediaPanel artifact={preview} />
              ) : isOffice(preview) ? (
                <OfficeArtifactView artifact={preview} />
              ) : preview.kind === 'html' || preview.kind === 'code' ? (
                <CodePanel
                  artifact={preview}
                  headerControls={
                    preview.kind === 'html' ? (
                      <PanelControls mode={mode} onCycle={() => setMode(nextMode(mode))} />
                    ) : undefined
                  }
                />
              ) : (
                <ArtifactPreview artifact={preview} />
              )}
            </div>
          </div>
        )}
      </Modal>
    </>
  )
}
