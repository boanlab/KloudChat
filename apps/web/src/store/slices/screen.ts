import type { Lang } from '@/lib/i18n'
import { holdDelete } from '@/store/deletes'
import { applyLang, applyTheme, darkQuery, initialLang, initialTheme } from '@/store/look'
import type { SidebarMode, State, StoreGet, StoreSet, Theme } from '@/store/state'

export const screenSlice = (set: StoreSet, get: StoreGet) => ({
  pendingDelete: null,
  deleteLater: (held) =>
    holdDelete(set, get, {
      ...held,
      restore: () => {
        held.restore()
        set({ pendingDelete: null })
      },
    }),
  theme: initialTheme,
  toggleTheme: () => {
    // 'system' stays until the first click, which picks the opposite of what is on screen
    const theme = get().theme
    const dark = theme === 'system' ? darkQuery.matches : theme === 'dark'
    const next: Theme = dark ? 'light' : 'dark'
    applyTheme(next)
    set({ theme: next })
  },
  lang: initialLang,
  toggleLang: () => {
    const next: Lang = get().lang === 'ko' ? 'en' : 'ko'
    applyLang(next)
    set({ lang: next })
  },
  // Three columns do not fit under ~1024px; start hidden there.
  sidebar: window.matchMedia('(min-width: 1024px)').matches ? 'full' : 'hidden',
  cycleSidebar: () =>
    set((s) => {
      // No rail on a narrow layout.
      const order: SidebarMode[] = window.matchMedia('(min-width: 1024px)').matches
        ? ['full', 'rail', 'hidden']
        : ['full', 'hidden']
      const at = order.indexOf(s.sidebar)
      return { sidebar: order[(at + 1) % order.length] ?? 'full' }
    }),
  draft: '',
  draftTo: null,
  setDraft: (draft, to = null) => set({ draft, draftTo: to }),
  pendingAttachment: null,
  pendingAttachmentTo: null,
  setPendingAttachment: (pendingAttachment, to = null) => set({ pendingAttachment, pendingAttachmentTo: to }),
  composerRestore: null,
  setComposerRestore: (composerRestore) => set({ composerRestore }),
  notice: null,
  setNotice: (notice) => set({ notice }),
  toast: null,
  setToast: (toast) => set({ toast }),
  outputPick: { report: null, slides: null },
  setOutputPick: (surface, value) => set((s) => ({ outputPick: { ...s.outputPick, [surface]: value } })),
  reasoningPick: {},
  setReasoningPick: (kind, mode) => set((s) => ({ reasoningPick: { ...s.reasoningPick, [kind]: mode } })),
}) satisfies Partial<State>
