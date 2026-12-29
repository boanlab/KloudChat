import { useEffect, useState } from 'react'
import { filesApi } from '@/lib/api'
import { useT } from '@/lib/useT'

/** The text read from a knowledge file, whole; its first lines until that arrives. */
export function SavedText({ fileId, preview }: { fileId: string; preview: string }) {
  const t = useT()
  const [read, setRead] = useState<{ text: string; truncated: boolean } | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let live = true
    filesApi.text(fileId)
      .then((found) => live && setRead(found))
      .catch(() => live && setFailed(true))
    return () => { live = false }
  }, [fileId])
  return (
    <>
      <div className="max-h-96 overflow-y-auto whitespace-pre-wrap">{read?.text ?? preview}</div>
      {read?.truncated && <p className="mt-1.5 text-xs text-faint">{t('내용이 길어 앞부분만 표시합니다.')}</p>}
      {failed && <p role="alert" className="mt-1.5 text-xs text-danger">{t('전체 내용을 불러오지 못해 앞부분만 표시합니다.')}</p>}
    </>
  )
}
