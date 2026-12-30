import { Loader2, Trash2, X } from 'lucide-react'
import { useCallback, useMemo, useState } from 'react'
import { Button, Modal } from '@/components/ui'
import { errorMessage } from '@/lib/api'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { useT } from '@/lib/useT'
import { cn } from '@/lib/utils'

/** Row selection by id, pruned to rows on screen. */
export function useBulkSelect<T extends { id: string }>(rows: T[]) {
  const [picked, setPicked] = useState<Set<string>>(new Set())
  // A phone's rows carry no checkbox until 「선택」 is pressed.
  const phone = useMediaQuery('(max-width: 40rem)')
  const [selecting, setSelecting] = useState(false)

  const present = useMemo(() => new Set(rows.map((r) => r.id)), [rows])
  const ids = useMemo(() => [...picked].filter((id) => present.has(id)), [picked, present])

  const toggle = useCallback((id: string) => {
    setPicked((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  const clear = useCallback(() => setPicked(new Set()), [])

  const allPicked = rows.length > 0 && rows.every((r) => picked.has(r.id))
  const toggleAll = useCallback(() => {
    setPicked(allPicked ? new Set() : new Set(rows.map((r) => r.id)))
  }, [allPicked, rows])

  const toggleSelecting = useCallback(() => {
    setSelecting((on) => !on)
    setPicked(new Set())
  }, [])

  return { picked, ids, count: ids.length, toggle, clear, allPicked, toggleAll, boxes: !phone || selecting, selecting, toggleSelecting }
}

/** A phone's way into picking rows; wider screens always show the checkboxes. */
export function SelectToggle({ pick, className }: { pick: { selecting: boolean; toggleSelecting: () => void }; className?: string }) {
  const t = useT()
  return (
    <Button variant="ghost" size="sm" className={cn('sm:hidden', className)} aria-pressed={pick.selecting} onClick={pick.toggleSelecting}>
      {t(pick.selecting ? '완료' : '선택')}
    </Button>
  )
}

/** Card checkbox; click doesn't reach the card. */
export function PickBox({
  checked,
  onChange,
  label,
  className = '',
}: {
  checked: boolean
  onChange: () => void
  label: string
  className?: string
}) {
  return (
    <label
      className={`grid size-8 shrink-0 cursor-pointer place-items-center ${className}`}
      onClick={(e) => e.stopPropagation()}
    >
      <input
        type="checkbox"
        checked={checked}
        aria-label={label}
        className="size-4 cursor-pointer accent-[var(--color-accent)]"
        onChange={(e) => {
          e.stopPropagation()
          onChange()
        }}
      />
    </label>
  )
}

/** Selection bar with bulk delete and confirmation. */
export function BulkBar({
  count,
  allPicked,
  onToggleAll,
  onClear,
  onDelete,
  title,
  note,
}: {
  count: number
  allPicked: boolean
  onToggleAll: () => void
  onClear: () => void
  onDelete: () => Promise<unknown>
  /** Noun for what is deleted: 「프로젝트」, 「아티팩트」. */
  title: string
  /** What the delete also takes, shown in the confirmation. */
  note?: string
}) {
  const t = useT()
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (count === 0) return null

  const run = async () => {
    setBusy(true)
    setError(null)
    try {
      await onDelete()
      setConfirming(false)
    } catch (err) {
      setError(errorMessage(err, t('삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2 rounded-card border border-accent/30 bg-accent-soft px-3 py-2 text-base max-sm:text-sm">
        <span className="font-medium">{t('{n}개 선택됨').replace('{n}', String(count))}</span>
        <Button size="sm" onClick={onToggleAll}>
          {allPicked ? t('모두 해제') : t('모두 선택')}
        </Button>
        {/* A phone leaves with 「완료」. */}
        <Button size="sm" className="max-sm:hidden" onClick={onClear}>
          <X size={13} />
          {t('선택 해제')}
        </Button>
        <Button size="sm" variant="danger" className="ml-auto" onClick={() => setConfirming(true)}>
          <Trash2 size={13} />
          {t('선택 삭제')}
        </Button>
      </div>

      <Modal
        open={confirming}
        onClose={() => setConfirming(false)}
        title={t('{n}개를 삭제할까요?').replace('{n}', String(count))}
        description={t('{title} {n}개를 삭제합니다.')
          .replace('{title}', title)
          .replace('{n}', String(count))}
      >
        <p className="text-base text-danger">
          {t('되돌릴 수 없습니다.')}
          {note ? ` ${note}` : ''}
        </p>
        {error && <p className="mt-3 text-base text-danger">{error}</p>}
        <div className="mt-4 flex justify-end gap-2">
          <Button onClick={() => setConfirming(false)}>{t('취소')}</Button>
          <Button variant="danger" disabled={busy} onClick={() => void run()}>
            {busy ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}
            {t('삭제')}
          </Button>
        </div>
      </Modal>
    </>
  )
}
