import { ChevronDown, Megaphone } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Markdown } from '@/components/chat/Markdown'
import { PageBody } from '@/components/layout/AppShell'
import { TopBar } from '@/components/layout/TopBar'
import { Badge, EmptyState, ReloadNotice } from '@/components/ui'
import { ListSkeleton } from '@/components/ui/Skeleton'
import { announcementIn, useAnnouncements } from '@/lib/announcements'
import { formatDay } from '@/lib/legal'
import { useT } from '@/lib/useT'
import { cn } from '@/lib/utils'
import { useStore } from '@/store/useStore'

/** 「공지사항」: newest first; opening the list counts as having seen it. */
export function AnnouncementsPage() {
  const t = useT()
  const lang = useStore((s) => s.lang)
  const rows = useAnnouncements((s) => s.rows)
  const failed = useAnnouncements((s) => s.failed)
  const load = useAnnouncements((s) => s.load)
  const markRead = useAnnouncements((s) => s.markRead)
  const asked = useSearchParams()[0].get('id')
  const [open, setOpen] = useState<string | null>(asked)
  // Still marked 「새 공지」 on this visit.
  const [fresh, setFresh] = useState<string[]>([])

  useEffect(() => {
    void load()
  }, [load])
  useEffect(() => {
    if (asked) setOpen(asked)
  }, [asked])
  useEffect(() => {
    const unread = rows?.filter((r) => r.unread).map((r) => r.id) ?? []
    if (!unread.length) return
    setFresh((held) => [...new Set([...held, ...unread])])
    markRead(unread)
  }, [rows, markRead])

  return (
    <>
      <TopBar left={<span className="text-base font-medium">{t('공지사항')}</span>} />
      <PageBody className="max-w-3xl">
        <h1 className="pb-5 text-2xl font-semibold tracking-tight max-sm:sr-only">{t('공지사항')}</h1>
        {!rows && failed ? (
          <ReloadNotice onRetry={() => void load()} />
        ) : !rows ? (
          <ListSkeleton />
        ) : rows.length === 0 ? (
          <EmptyState icon={<Megaphone size={18} />} title={t('공지사항이 없습니다')} />
        ) : (
          <ul className="divide-y divide-line overflow-hidden rounded-card border border-line bg-panel">
            {rows.map((row) => {
              const { title, body } = announcementIn(lang, row)
              const shown = open === row.id
              return (
                <li key={row.id}>
                  <button
                    type="button"
                    aria-expanded={shown}
                    onClick={() => setOpen(shown ? null : row.id)}
                    className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-elevated"
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block text-base font-medium">{title}</span>
                      <span className="mt-1 flex flex-wrap items-center gap-1.5 text-sm text-muted">
                        {row.important && <Badge tone="warn">{t('중요')}</Badge>}
                        {fresh.includes(row.id) && <Badge tone="accent">{t('새 공지')}</Badge>}
                        {formatDay(row.startsOn)}
                      </span>
                    </span>
                    <ChevronDown size={16} aria-hidden className={cn('mt-1 shrink-0 text-faint transition-transform', shown && 'rotate-180')} />
                  </button>
                  {shown && (
                    <div className="border-t border-line px-4 py-3">
                      <Markdown>{body || t('추가 내용이 없습니다.')}</Markdown>
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </PageBody>
    </>
  )
}
