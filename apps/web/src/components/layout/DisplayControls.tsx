import { Languages } from 'lucide-react'
import { Button } from '@/components/ui'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'
import { InstallButton } from './InstallButton'
import { ThemeToggle } from './ThemeToggle'

/** App install, language and theme: in the top bar, or in a phone's drawer. */
export function DisplayControls() {
  const { lang, toggleLang } = useStore()
  const t = useT()
  return (
    <>
      <InstallButton />
      <Button
        variant="ghost"
        size="sm"
        onClick={toggleLang}
        /* aria-label includes the visible text it replaces. */
        aria-label={`${t('언어 전환')} · ${lang === 'ko' ? 'EN' : '한'}`}
        title={t('언어 전환')}
      >
        <Languages size={16} />
        <span className="text-sm font-medium">{lang === 'ko' ? 'EN' : '한'}</span>
      </Button>
      <ThemeToggle />
    </>
  )
}
