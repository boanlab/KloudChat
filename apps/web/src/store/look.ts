/** Theme and language of this browser. */
import type { Lang } from '@/lib/i18n'
import type { Theme } from '@/store/state'

// `system` is stored as-is, never the resolved colour, so the OS setting keeps applying.
export const darkQuery = window.matchMedia('(prefers-color-scheme: dark)')

export const initialTheme: Theme = (localStorage.getItem('kchat-theme') as Theme | null) ?? 'system'

let currentTheme: Theme = initialTheme

export function applyTheme(theme: Theme) {
  currentTheme = theme
  const dark = theme === 'system' ? darkQuery.matches : theme === 'dark'
  document.documentElement.classList.toggle('dark', dark)
  localStorage.setItem('kchat-theme', theme)
}

export const initialLang: Lang =
  (localStorage.getItem('kchat-lang') as Lang | null) ??
  (navigator.language?.toLowerCase().startsWith('ko') ? 'ko' : 'en')

export function applyLang(lang: Lang) {
  document.documentElement.lang = lang
  localStorage.setItem('kchat-lang', lang)
}

applyTheme(initialTheme)

darkQuery.addEventListener('change', () => {
  if (currentTheme === 'system') applyTheme('system')
})

applyLang(initialLang)
