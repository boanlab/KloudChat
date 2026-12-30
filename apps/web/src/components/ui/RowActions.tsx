import { MoreHorizontal } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Button, Dropdown } from '@/components/ui'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { useT } from '@/lib/useT'

/** A list row's icon buttons. A phone folds them into one ⋯ sheet, where each shows its `title` as words. */
export function RowActions({ name, picking, children }: {
  name: string
  /** Rows are being ticked: the name takes the room on a phone. */
  picking?: boolean
  children: ReactNode
}) {
  const t = useT()
  const phone = useMediaQuery('(max-width: 40rem)')
  const [open, setOpen] = useState(false)
  if (!phone) return <>{children}</>
  if (picking) return null
  const label = t('{name} 더보기').replace('{name}', name)
  return (
    <Dropdown
      sheet
      open={open}
      onOpenChange={setOpen}
      label={label}
      trigger={() => (
        <Button variant="ghost" size="icon" aria-label={label}>
          <MoreHorizontal size={16} />
        </Button>
      )}
    >
      <p className="truncate px-2.5 pt-1 pb-2 text-sm text-faint">{name}</p>
      <div className="row-actions-sheet" onClick={() => setOpen(false)}>
        {children}
      </div>
    </Dropdown>
  )
}
