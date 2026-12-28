import { Loader2, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button } from '@/components/ui'
import { errorMessage } from '@/lib/api'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'
import type { Artifact } from '@/types'

/** A web report or deck made before documents became files: it opens as its file (a 한글 file, a
 *  PowerPoint file), made once on the server, and `onFile` gets that file. */
export function WebDocumentAsFile({
  artifact,
  onFile,
  onClose,
}: {
  artifact: Extract<Artifact, { kind: 'report' | 'deck' }>
  onFile?: (file: Artifact) => void
  /** Shown in a panel: its close button, as every panel has one. */
  onClose?: () => void
}) {
  const t = useT()
  const asFile = useStore((s) => s.openWebDocumentAsFile)
  const [failed, setFailed] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const { id } = artifact
  useEffect(() => {
    let live = true
    asFile(id)
      .then((file) => live && onFile?.(file))
      .catch((err: unknown) =>
        live && setFailed(errorMessage(err, t('파일로 열지 못했습니다. 잠시 뒤 다시 시도하세요.'))))
    return () => {
      live = false
    }
    // onFile is the caller's; the conversion runs once per document and attempt
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, attempt, asFile, t])
  return (
    <div className="relative grid h-full place-items-center p-6 text-center text-sm text-muted">
      {onClose && (
        <Button variant="ghost" size="icon" aria-label={t('닫기')} title={t('닫기')} onClick={onClose}
          className="absolute right-2 top-2">
          <X size={15} />
        </Button>
      )}
      {failed ? (
        <div className="grid justify-items-center gap-3">
          <p role="alert">{failed}</p>
          <Button
            size="sm"
            onClick={() => {
              setFailed(null)
              setAttempt((n) => n + 1)
            }}
          >
            {t('다시 시도')}
          </Button>
        </div>
      ) : (
        <span className="flex items-center gap-2">
          <Loader2 size={15} className="animate-spin" />
          {artifact.kind === 'deck' ? t('PowerPoint 파일로 여는 중…') : t('한글 파일로 여는 중…')}
        </span>
      )}
    </div>
  )
}
