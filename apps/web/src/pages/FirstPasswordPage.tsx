import { KeyRound } from 'lucide-react'
import { ThemeToggle } from '@/components/layout/ThemeToggle'
import { Button } from '@/components/ui'
import { usePageTitle } from '@/lib/pageTitle'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'
import { PasswordSection } from './settings/PasswordSection'

/** Signed in with a password someone else set: a new one comes before the app. */
export function FirstPasswordPage() {
  const t = useT()
  const logout = useStore((s) => s.logout)
  const title = t('새 비밀번호를 정해 주세요')
  usePageTitle(title)
  return (
    <main className="relative flex h-full overflow-y-auto bg-bg p-6 text-fg">
      <ThemeToggle className="absolute top-5 right-5" />
      <div className="m-auto w-full max-w-sm">
        <div className="mb-5 grid size-12 place-items-center rounded-panel bg-accent-soft text-accent">
          <KeyRound size={22} />
        </div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-2 mb-5 text-base leading-relaxed text-muted">
          {t('지금 비밀번호는 관리자가 정한 것입니다. 본인만 아는 비밀번호로 바꾸면 바로 사용할 수 있습니다.')}
        </p>
        <PasswordSection alone />
        <Button variant="ghost" className="mt-2 w-full" onClick={() => void logout()}>
          {t('로그아웃')}
        </Button>
      </div>
    </main>
  )
}
