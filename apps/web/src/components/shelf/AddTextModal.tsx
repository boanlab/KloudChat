import { Loader2 } from 'lucide-react'
import { useState } from 'react'
import { Button, Field, Input, Modal, Textarea } from '@/components/ui'
import { errorMessage, shelfApi, type FileRow } from '@/lib/api'
import { useT } from '@/lib/useT'

/** Pasted text as a project source (kept like an uploaded `.txt`, searched like any file). */
export function AddTextModal({
  projectId,
  open,
  onClose,
  onAdded,
}: {
  projectId: string
  open: boolean
  onClose: () => void
  onAdded: (row: FileRow) => void
}) {
  const t = useT()
  const [title, setTitle] = useState('')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const save = async () => {
    if (!text.trim()) {
      setError(t('추가할 텍스트를 붙여넣으세요.'))
      return
    }
    setBusy(true)
    setError(null)
    try {
      onAdded(await shelfApi.addText(projectId, title, text))
      setTitle('')
      setText('')
      onClose()
    } catch (err) {
      setError(errorMessage(err, t('자료로 추가하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => !busy && onClose()}
      title={t('텍스트 붙여넣기')}
      description={t('붙여넣은 텍스트를 프로젝트 자료로 저장합니다.')}
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>{t('취소')}</Button>
          <Button variant="primary" onClick={() => void save()} aria-busy={busy || undefined}>
            {busy && <Loader2 size={14} className="animate-spin" aria-hidden />}
            {t('자료로 추가')}
          </Button>
        </>
      }
    >
      <Field label={t('제목')}>
        <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={t('비워 두면 첫 줄을 제목으로 사용합니다')} />
      </Field>
      <Field label={t('내용')} required error={error}>
        <Textarea rows={10} value={text} onChange={(e) => { setText(e.target.value); setError(null) }} />
      </Field>
    </Modal>
  )
}
