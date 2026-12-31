import { Megaphone, X } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { announcementIn, useAnnouncements } from '@/lib/announcements'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'

/** The newest important announcement not yet closed, above the screen. */
export function AnnouncementBar() {
  const t = useT()
  const lang = useStore((s) => s.lang)
  const row = useAnnouncements((s) => s.rows?.find((r) => r.bar))
  const markRead = useAnnouncements((s) => s.markRead)
  const listed = useLocation().pathname.startsWith('/announcements')
  if (!row || listed) return null
  const { title } = announcementIn(lang, row)
  return (
    <aside aria-label={t('중요 공지')} className="flex shrink-0 items-center gap-2 border-b border-accent/25 bg-accent-soft px-4 py-1.5 text-base">
      <Megaphone size={15} className="shrink-0 text-accent" aria-hidden />
      <Link to={`/announcements?id=${row.id}`} className="min-w-0 flex-1 py-0.5 line-clamp-2 hover:underline sm:line-clamp-1" title={title}>
        {title}
      </Link>
      <button
        type="button"
        onClick={() => markRead([row.id])}
        aria-label={t('공지 닫기')}
        className="grid size-7 shrink-0 place-items-center rounded-control text-muted hover:bg-panel hover:text-fg"
      >
        <X size={15} />
      </button>
    </aside>
  )
}
