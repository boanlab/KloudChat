/** 「공지사항」 client: what is up, what is new, and the bar above every screen. */
import { useEffect } from 'react'
import { create } from 'zustand'
import { announcementsApi } from '@/lib/api'
import { useStore } from '@/store/useStore'

export interface AnnouncementText {
  id: string
  titleKo: string
  titleEn: string
  bodyKo: string
  bodyEn: string
}

export interface Announcement extends AnnouncementText {
  important: boolean
  startsOn: string
  unread: boolean
  /** Shown above every screen until closed or over. */
  bar: boolean
}

export interface AnnouncementDraft extends Omit<AnnouncementText, 'id'> {
  important: boolean
  onLogin: boolean
  startsOn: string | null
  endsOn: string | null
}

export interface AnnouncementRow extends AnnouncementDraft {
  id: string
  startsOn: string
  state: 'scheduled' | 'showing' | 'over'
}

/** The screen's language, else the Korean. */
export const announcementIn = (lang: string, row: AnnouncementText) => ({
  title: (lang === 'en' && row.titleEn) || row.titleKo,
  body: (lang === 'en' && row.bodyEn) || row.bodyKo,
})

interface AnnouncementStore {
  rows: Announcement[] | null
  failed: boolean
  load: () => Promise<void>
  markRead: (ids: string[]) => void
}

export const useAnnouncements = create<AnnouncementStore>((set) => ({
  rows: null,
  failed: false,
  load: async () => {
    try {
      const rows = await announcementsApi.list()
      set({ rows: Array.isArray(rows) ? rows : [], failed: false })
    } catch {
      // Rows already here stay up.
      set({ failed: true })
    }
  },
  markRead: (ids) => {
    if (!ids.length) return
    set((s) => ({ rows: s.rows?.map((r) => (ids.includes(r.id) ? { ...r, unread: false, bar: false } : r)) ?? null }))
    // Not saved: it shows again on the next load.
    void announcementsApi.read(ids).catch(() => undefined)
  },
}))

export const useUnreadAnnouncements = () => useAnnouncements((s) => s.rows?.filter((r) => r.unread).length ?? 0)

/** Read on sign-in and every few minutes after. Mounted once, in the shell. */
export function useAnnouncementWatch() {
  const load = useAnnouncements((s) => s.load)
  const userId = useStore((s) => s.user?.id)
  useEffect(() => {
    if (!userId) return
    useAnnouncements.setState({ rows: null, failed: false })
    void load()
    const timer = setInterval(() => void load(), 5 * 60_000)
    return () => clearInterval(timer)
  }, [userId, load])
}
