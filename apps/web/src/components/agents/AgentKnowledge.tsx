import { CircleAlert, FileText, Globe, Loader2, Paperclip, RefreshCw, Trash2, TriangleAlert } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Button, Field, Input } from '@/components/ui'
import { agentsApi, downloadFile, errorMessage, type FileRow } from '@/lib/api'
import { uploadFailure } from '@/lib/failures'
import { useFileDrop } from '@/lib/useFileDrop'
import { isReading, ocrNote, useOcrProgress } from '@/lib/ocr'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'

/** Documents the agent searches by tool call (project files go into every turn); needs a saved agent. */
export function AgentKnowledge({
  agentId,
  onKnowledgeChange,
  onNeedAgent,
}: {
  agentId: string | null
  onKnowledgeChange?: (available: boolean) => void
  /** Saves an unsaved agent for its first file; resolves to its id, or null. */
  onNeedAgent?: () => Promise<string | null>
}) {
  const t = useT()
  const [rows, setRows] = useState<FileRow[]>([])
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState<'file' | 'url' | 'reindex' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [loadTry, setLoadTry] = useState(0)
  const deleteLater = useStore((s) => s.deleteLater)
  const setNotice = useStore((s) => s.setNotice)
  /** Shown once the first file saved the agent. */
  const [savedNote, setSavedNote] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const rowsRef = useRef<FileRow[]>([])
  // Drop hook above the early return; its uploader below, bridged by a ref.
  const addFilesRef = useRef<(files: File[]) => void>(() => {})
  const { over: dragging, handlers: dropHandlers } = useFileDrop(
    (files) => addFilesRef.current(files),
    !!agentId,
  )

  const replaceRows = useCallback(
    (next: FileRow[]) => {
      rowsRef.current = next
      setRows(next)
      onKnowledgeChange?.(next.some((row) => !row.error && row.tokens > 0))
    },
    [onKnowledgeChange],
  )

  // Scanned document read in the background; row follows the pages.
  useOcrProgress(rows, (row) =>
    replaceRows(rowsRef.current.map((item) => (item.id === row.id ? row : item))),
  )

  useEffect(() => {
    if (!agentId) {
      rowsRef.current = []
      setRows([])
      return
    }
    let live = true
    void agentsApi.knowledge
      .list(agentId)
      .then((r) => {
        if (!live) return
        replaceRows(r)
        setLoadFailed(false)
      })
      .catch(() => live && setLoadFailed(true))
    return () => {
      live = false
    }
  }, [agentId, replaceRows, loadTry])

  if (!agentId) {
    if (onNeedAgent) {
      // First file saves the agent, then attaches; saved id re-renders.
      const attachFirst = async (picked: File) => {
        setBusy('file')
        setError(null)
        try {
          const id = await onNeedAgent()
          if (id) {
            await agentsApi.knowledge.upload(id, picked)
            setSavedNote(true)
            // the list was read when the agent was saved, before this file was up
            setLoadTry((n) => n + 1)
          }
        } catch (err) {
          setError(uploadFailure(err, t))
        } finally {
          setBusy(null)
          if (fileInput.current) fileInput.current.value = ''
        }
      }
      return (
        <div className="space-y-2">
          <p className="text-sm text-faint">
            {t('파일을 첨부하면 에이전트가 먼저 저장됩니다.')}
          </p>
          <input
            ref={fileInput}
            type="file"
            className="hidden"
            aria-label={t('자료 파일')}
            onChange={(e) => {
              const picked = e.target.files?.[0]
              if (picked) void attachFirst(picked)
            }}
          />
          <Button size="sm" disabled={busy !== null} onClick={() => fileInput.current?.click()}>
            {busy === 'file' ? <Loader2 size={13} className="animate-spin" /> : <Paperclip size={13} />}
            {t('파일 첨부')}
          </Button>
          {error && <p role="status" className="text-sm text-danger">{error}</p>}
        </div>
      )
    }
    return (
      <Field label={t('자료')} hint={t('에이전트를 저장하면 자료를 첨부할 수 있습니다')}>
        <p className="text-base text-faint">
          {t('파일이나 URL을 첨부하면 에이전트가 그 내용을 검색해 답변합니다.')}
        </p>
      </Field>
    )
  }

  const addFile = async (picked: File) => {
    setBusy('file')
    setError(null)
    try {
      const row = await agentsApi.knowledge.upload(agentId, picked)
      replaceRows([row, ...rowsRef.current])
    } catch (err) {
      setError(uploadFailure(err, t))
    } finally {
      setBusy(null)
      if (fileInput.current) fileInput.current.value = ''
    }
  }

  // Sequential: rows keep drop order.
  const addFiles = async (picked: File[]) => {
    for (const file of picked) await addFile(file)
  }
  addFilesRef.current = addFiles

  const addUrl = async () => {
    setBusy('url')
    setError(null)
    try {
      const row = await agentsApi.knowledge.addUrl(agentId, url.trim())
      replaceRows([row, ...rowsRef.current])
      setUrl('')
    } catch (err) {
      setError(errorMessage(err, t('페이지를 읽지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(null)
    }
  }

  const reindex = async () => {
    setBusy('reindex')
    setError(null)
    try {
      // All rows: rebuilds vectors from an older embedding model.
      await agentsApi.knowledge.reindex(agentId, true)
      replaceRows(await agentsApi.knowledge.list(agentId))
    } catch (err) {
      setError(errorMessage(err, t('색인하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(null)
    }
  }

  const openFile = async (id: string, name: string) => {
    setError(null)
    try {
      await downloadFile(id, name)
    } catch (err) {
      setError(errorMessage(err, t('파일을 내려받지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    }
  }

  // Gone from the list at once, sent after the undo window; a refusal puts it back.
  const remove = (file: FileRow) => {
    const at = rowsRef.current.findIndex((f) => f.id === file.id)
    replaceRows(rowsRef.current.filter((f) => f.id !== file.id))
    const putBack = () => {
      if (rowsRef.current.some((f) => f.id === file.id)) return
      const next = [...rowsRef.current]
      next.splice(Math.max(0, at), 0, file)
      replaceRows(next)
    }
    void deleteLater({
      label: file.name,
      restore: putBack,
      commit: () =>
        agentsApi.knowledge.remove(agentId, file.id).catch((err: unknown) => {
          putBack()
          const failed = t('삭제하지 못했습니다: {name}').replace('{name}', file.name)
          setNotice(errorMessage(err, failed))
        }),
    })
  }

  return (
    <Field
      label={t('자료')}
      hint={t('에이전트가 이 자료를 먼저 검색해 답변합니다.')}
    >
      <div className="relative space-y-2" {...dropHandlers}>
        {savedNote && (
          <p role="status" className="text-sm text-muted" data-testid="agent-saved-for-file">
            {t('자료를 첨부하기 위해 에이전트를 저장했습니다.')}
          </p>
        )}
        {dragging && (
          <div className="pointer-events-none absolute inset-0 z-10 grid place-items-center rounded-card border-2 border-dashed border-accent bg-accent-soft/90 text-base font-medium text-accent">
            {t('여기에 놓으면 자료로 추가됩니다')}
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          <input
            ref={fileInput}
            type="file"
            multiple
            aria-label={t('자료 파일')}
            className="block text-base file:mr-3 file:rounded-control file:border file:border-line file:bg-elevated file:px-3 file:py-1.5 file:text-base"
            onChange={(e) => {
              const picked = Array.from(e.target.files ?? [])
              if (picked.length) void addFiles(picked)
            }}
          />
          {busy === 'file' && <Loader2 size={14} className="animate-spin self-center text-faint" />}
        </div>

        <div className="flex gap-2">
          <Input
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && url.trim()) {
                e.preventDefault()
                void addUrl()
              }
            }}
            placeholder="https://…"
            aria-label={t('자료 URL')}
            className="font-mono text-sm"
          />
          <Button disabled={busy !== null || !url.trim()} onClick={() => void addUrl()}>
            {busy === 'url' ? <Loader2 size={13} className="animate-spin" /> : <Globe size={13} />}
            {t('URL 추가')}
          </Button>
        </div>

        {error && <p className="text-base text-danger">{error}</p>}

        {loadFailed && rows.length === 0 ? (
          <p
            role="alert"
            className="flex flex-wrap items-center gap-x-2 text-base text-danger"
            data-testid="agent-knowledge-failed"
          >
            {t('자료 목록을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')}
            <button
              type="button"
              className="text-accent underline hover:no-underline"
              onClick={() => setLoadTry((n) => n + 1)}
            >
              {t('다시 시도')}
            </button>
          </p>
        ) : rows.length === 0 ? (
          <p className="text-base text-faint">{t('아직 첨부한 자료가 없습니다.')}</p>
        ) : (
          <ul className="space-y-1">
            {rows.map((f) => (
              <li
                key={f.id}
                className="flex items-center gap-2 rounded-control border border-line bg-panel px-2.5 py-1.5 text-base"
              >
                {f.sourceUrl ? (
                  <Globe size={13} className="shrink-0 text-faint" />
                ) : (
                  <FileText size={13} className="shrink-0 text-faint" />
                )}
                {/* URL row: no blob; name links to the source. */}
                {f.sourceUrl ? (
                  <a
                    href={f.sourceUrl}
                    target="_blank"
                    rel="noreferrer"
                    title={f.sourceUrl}
                    className="min-w-0 flex-1 truncate text-accent hover:underline"
                  >
                    {f.name}
                  </a>
                ) : (
                  <button
                    onClick={() => void openFile(f.id, f.name)}
                    title={t('원본 파일 내려받기')}
                    className="min-w-0 flex-1 truncate text-left text-accent hover:underline"
                  >
                    {f.name}
                  </button>
                )}
                {f.error ? (
                  <span className="flex items-center gap-1 text-xs text-warn">
                    <TriangleAlert size={11} />
                    {t('읽지 못함')}
                  </span>
                ) : (
                  <>
                    {(() => {
                      const reading = ocrNote(f, t)
                      return reading ? (
                        <span
                          data-ocr={f.ocrState ?? undefined}
                          className={
                            reading.tone === 'warn'
                              ? 'flex shrink-0 items-center gap-1 text-xs text-warn'
                              : 'flex shrink-0 items-center gap-1 text-xs text-faint'
                          }
                        >
                          {isReading(f) && <Loader2 size={11} className="animate-spin" />}
                          {reading.text}
                        </span>
                      ) : null
                    })()}
                    {/* Un-indexed rows: word search only. */}
                    {f.indexed === false && !isReading(f) && (
                      <span
                        title={t('단어 검색은 가능하지만 의미 기반 검색에는 아직 포함되지 않았습니다')}
                        className="flex shrink-0 items-center gap-1 text-xs text-faint"
                      >
                        <CircleAlert size={11} />
                        {t('색인되지 않음')}
                      </span>
                    )}
                    <span className="shrink-0 text-xs text-faint tabular-nums">
                      {t.n('{n} 토큰', f.tokens)}
                    </span>
                  </>
                )}
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={t('{name} 삭제').replace('{name}', f.name)}
                  onClick={() => remove(f)}
                >
                  <Trash2 size={13} />
                </Button>
              </li>
            ))}
          </ul>
        )}
        {rows.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <p className="flex min-w-0 flex-1 max-sm:basis-32 items-center gap-1.5 text-xs text-faint">
              <Paperclip size={10} />
              {t('URL은 추가한 시점의 내용으로 저장됩니다.')}
            </p>
            {rows.some((f) => f.indexed === false && !f.error) && (
              <Button size="sm" disabled={busy !== null} onClick={() => void reindex()}>
                {busy === 'reindex' ? (
                  <Loader2 size={13} className="animate-spin" />
                ) : (
                  <RefreshCw size={13} />
                )}
                {t('색인하기')}
              </Button>
            )}
          </div>
        )}
      </div>
    </Field>
  )
}
