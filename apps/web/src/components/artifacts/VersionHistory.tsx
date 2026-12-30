import { History } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Badge, Button, ConfirmDialog, Modal } from '@/components/ui'
import { ApiError, artifactsApi, errorMessage } from '@/lib/api'
import type { ArtifactVersionRow } from '@/lib/api'
import { useStore } from '@/store/useStore'
import { useT, useTIn } from '@/lib/useT'
import { RelTime } from '@/components/ui/RelTime'

function historicalText(data: Record<string, unknown> | null): string {
  if (!data) return ''
  const plain = (value: unknown) => String(value ?? '')
    .replace(/<[^>]*>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  if (Array.isArray(data.sections)) {
    return data.sections.map((row) => {
      const section = row as Record<string, unknown>
      return [plain(section.heading), plain(section.content)].filter(Boolean).join('\n')
    }).filter(Boolean).join('\n\n').slice(0, 5000)
  }
  if (Array.isArray(data.slides)) {
    return data.slides.map((row, index) => {
      const slide = row as Record<string, unknown>
      const bullets = Array.isArray(slide.bullets) ? slide.bullets.map(plain).join('\n') : ''
      return [`${index + 1}. ${plain(slide.title)}`, plain(slide.body), bullets].filter(Boolean).join('\n')
    }).filter(Boolean).join('\n\n').slice(0, 5000)
  }
  // an office file's version: the text read from it
  if (typeof data.text === 'string') return data.text.slice(0, 5000)
  return JSON.stringify(data, null, 2).slice(0, 5000)
}

type VersionComparison = {
  unit: '절' | '장'
  added: number
  removed: number
  modified: number
  moved: number
  unchanged: number
}

function compareVersion(
  historical: Record<string, unknown> | null,
  current: unknown,
): VersionComparison | null {
  if (!historical || !current || typeof current !== 'object') return null
  const currentData = current as Record<string, unknown>
  const field = Array.isArray(historical.sections) && Array.isArray(currentData.sections)
    ? 'sections'
    : Array.isArray(historical.slides) && Array.isArray(currentData.slides)
      ? 'slides'
      : null
  if (!field) return null
  const oldRows = historical[field] as Array<Record<string, unknown>>
  const currentRows = currentData[field] as Array<Record<string, unknown>>
  const keyed = (rows: Array<Record<string, unknown>>) => new Map(
    rows.map((row, index) => [String(row.id ?? `at-${index}`), row]),
  )
  const oldById = keyed(oldRows)
  const currentById = keyed(currentRows)
  const oldPosition = new Map(oldRows.map((row, index) => [String(row.id ?? `at-${index}`), index]))
  const currentPosition = new Map(currentRows.map((row, index) => [String(row.id ?? `at-${index}`), index]))
  let modified = 0
  let unchanged = 0
  for (const [id, row] of oldById) {
    const now = currentById.get(id)
    if (!now) continue
    if (JSON.stringify(row) === JSON.stringify(now)) unchanged += 1
    else modified += 1
  }
  return {
    unit: field === 'sections' ? '절' : '장',
    added: [...currentById.keys()].filter((id) => !oldById.has(id)).length,
    removed: [...oldById.keys()].filter((id) => !currentById.has(id)).length,
    modified,
    moved: [...oldById.keys()].filter((id) => currentById.has(id) && oldPosition.get(id) !== currentPosition.get(id)).length,
    unchanged,
  }
}

/** Version list, preview and restore for any artifact kind. */
export function VersionHistory({
  artifact,
  onRestored,
  hasUnsavedChanges = false,
  currentData,
  bare = false,
  request = null,
}: {
  artifact: { id: string; title: string; version: number }
  /** After a restore, so the panel drops local drafts. */
  onRestored?: () => void
  hasUnsavedChanges?: boolean
  currentData?: unknown
  /** No own button: opened by `request`. */
  bare?: boolean
  /** Opens history (new `nonce` each time). */
  request?: { nonce: number } | null
}) {
  const t = useT()
  const tDiff = useTIn('versionDiff')
  const counted = (n: number, unit: '절' | '장') => (unit === '절' ? tDiff('{n}절') : tDiff('{n}장')).replace('{n}', String(n))
  const refreshArtifact = useStore((s) => s.refreshArtifact)
  const [open, setOpen] = useState(false)
  const [versions, setVersions] = useState<ArtifactVersionRow[] | null>(null)
  const [restoring, setRestoring] = useState<number | null>(null)
  const [pendingRestore, setPendingRestore] = useState<number | null>(null)
  const [preview, setPreview] = useState<{ version: number; text: string; comparison: VersionComparison | null } | null>(null)
  const [previewing, setPreviewing] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  const openHistory = async () => {
    setOpen(true)
    setError(null)
    setPreview(null)
    setVersions(null)
    try {
      setVersions(await artifactsApi.versions(artifact.id))
    } catch (err) {
      setVersions([])
      setError(errorMessage(err, t('버전 기록을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    }
  }

  const restore = async (version: number) => {
    setRestoring(version)
    setError(null)
    try {
      // Conditional on the version on screen, so a concurrent save is not silently replaced.
      await artifactsApi.restore(artifact.id, version, artifact.version)
      await refreshArtifact(artifact.id)
      onRestored?.()
      setOpen(false)
    } catch (err) {
      setError(errorMessage(err, t('되돌리지 못했습니다. 잠시 뒤 다시 시도하세요.')))
      // 409: someone saved since; catch the panel up so the next try starts from that save
      if (err instanceof ApiError && err.status === 409) void refreshArtifact(artifact.id)
    } finally {
      setRestoring(null)
    }
  }

  const previewVersion = async (version: number) => {
    setPreviewing(version)
    setError(null)
    try {
      const row = await artifactsApi.version(artifact.id, version)
      setPreview({
        version,
        text: historicalText(row.data),
        comparison: compareVersion(row.data, currentData),
      })
    } catch (err) {
      setError(errorMessage(err, t('이전 내용을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setPreviewing(null)
    }
  }

  const versionAsk = useStore((s) => (s.versionAsk?.artifactId === artifact.id ? s.versionAsk : null))
  const clearVersionAsk = useStore((s) => s.clearVersionAsk)
  useEffect(() => {
    if (!versionAsk) return
    clearVersionAsk()
    void openHistory().then(() => previewVersion(versionAsk.version))
    // Only a new ask opens it; functions recreated every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAsk])

  const asked = request?.nonce
  useEffect(() => {
    if (!asked || !request) return
    void openHistory()
    // Only a new request opens it; functions recreated every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asked])

  return (
    <>
      {/* aria-label replaces the visible text */}
      {!bare && <Button
        size="sm"
        aria-label={`${t('버전 기록')} · ${t('저장 버전')} v${artifact.version}`}
        onClick={() => void openHistory()}
      >
        <History size={13} />
        {t('저장 버전')} v{artifact.version}
      </Button>}

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title={t('버전 기록')}
        description={`${artifact.title} · ${t('현재')} v${artifact.version}`}
      >
        <div className="space-y-1.5">
          {versions === null && <p className="text-base text-faint">{t('불러오는 중…')}</p>}
          {versions?.length === 0 && !error && (
            <p className="text-base text-faint">{t('아직 저장된 이전 버전이 없습니다.')}</p>
          )}
          {/* Server returns superseded revisions only. */}
          {versions?.map(({ version: v, summary, createdAt }) => (
            <div
              key={v}
              className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-2 rounded-card border border-line px-3 py-2.5 sm:grid-cols-[auto_minmax(0,1fr)_auto]"
            >
              <Badge>v{v}</Badge>
              <div className="min-w-0 flex-1">
                <p className="text-base">{summary || (v === 1 ? t('처음 만든 버전') : t('편집'))}</p>
                <p className="text-xs text-faint"><RelTime iso={createdAt} /></p>
              </div>
              <div className="col-span-2 flex flex-wrap justify-end gap-1.5 sm:col-span-1">
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={previewing !== null || restoring !== null}
                  aria-label={t('v{n} 내용 보기').replace('{n}', String(v))}
                  onClick={() => void previewVersion(v)}
                >
                  {previewing === v ? t('불러오는 중…') : t('내용 보기')}
                </Button>
                <Button
                  size="sm"
                  disabled={restoring !== null}
                  aria-label={t('v{n} 복원').replace('{n}', String(v))}
                  onClick={() => setPendingRestore(v)}
                >
                  {restoring === v ? t('복원 중…') : t('되돌리기')}
                </Button>
              </div>
            </div>
          ))}
          {preview && (
            <section aria-label={t('v{n} 내용 미리보기').replace('{n}', String(preview.version))} className="mt-3 rounded-card border border-line bg-elevated p-3">
              <div className="mb-2 flex items-center gap-2">
                <Badge>v{preview.version}</Badge>
                <p className="text-sm font-medium">{t('이전 내용')}</p>
              </div>
              {preview.comparison && (
                <div aria-label={t('현재 버전과 변경 내용 비교')} className="mb-3 flex flex-wrap gap-1.5">
                  <Badge>{tDiff('추가')} {counted(preview.comparison.added, preview.comparison.unit)}</Badge>
                  <Badge>{tDiff('삭제')} {counted(preview.comparison.removed, preview.comparison.unit)}</Badge>
                  <Badge>{tDiff('수정')} {counted(preview.comparison.modified, preview.comparison.unit)}</Badge>
                  <Badge>{tDiff('이동')} {counted(preview.comparison.moved, preview.comparison.unit)}</Badge>
                  <span className="self-center text-xs text-faint">
                    {t('동일')} {counted(preview.comparison.unchanged, preview.comparison.unit)}
                  </span>
                </div>
              )}
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words font-sans text-sm leading-relaxed text-muted">
                {preview.text || t('표시할 텍스트가 없습니다.')}
              </pre>
            </section>
          )}
          {error && <p className="mt-2 text-base text-danger">{error}</p>}
        </div>
      </Modal>
      <ConfirmDialog
        open={pendingRestore !== null}
        onClose={() => setPendingRestore(null)}
        title={t('v{n} 버전을 복원할까요?').replace('{n}', String(pendingRestore ?? ''))}
        description={hasUnsavedChanges
          ? t('저장하지 않은 변경 내용은 사라집니다. 현재 저장된 버전은 버전 기록에 남습니다.')
          : t('현재 저장된 버전은 버전 기록에 남아 있어 다시 복원할 수 있습니다.')}
        confirmLabel={t('이 버전 복원')}
        onConfirm={() => {
          const version = pendingRestore
          setPendingRestore(null)
          if (version !== null) void restore(version)
        }}
      />
    </>
  )
}
