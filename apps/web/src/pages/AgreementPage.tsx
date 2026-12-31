import { FileCheck, Loader2 } from 'lucide-react'
import { useRef, useState } from 'react'
import { AgreementBoxes } from '@/components/auth/AgreementBoxes'
import { ThemeToggle } from '@/components/layout/ThemeToggle'
import { Button } from '@/components/ui'
import { errorMessage } from '@/lib/api'
import { missesAgreement, type Agreed } from '@/lib/legal'
import { usePageTitle } from '@/lib/pageTitle'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'

/** After sign-in, before the app: published terms this account has not agreed to. */
export function AgreementPage() {
  const t = useT()
  const due = useStore((s) => s.agreementsDue)
  const agree = useStore((s) => s.agree)
  const logout = useStore((s) => s.logout)
  const [agreed, setAgreed] = useState<Agreed>({})
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const boxes = useRef<HTMLFieldSetElement>(null)
  const revised = due.some((d) => d.revised)
  const title = revised ? t('약관이 변경되었습니다') : t('약관에 동의해 주세요')
  usePageTitle(title)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    if (missesAgreement(due, agreed)) {
      setError(t('모든 항목에 동의해야 계속할 수 있습니다.'))
      boxes.current?.querySelector<HTMLInputElement>('input:not(:checked)')?.focus()
      return
    }
    setBusy(true)
    setError(null)
    try {
      await agree(agreed)
    } catch (err) {
      setError(errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="relative flex h-full overflow-y-auto bg-bg p-6 text-fg">
      <ThemeToggle className="absolute top-5 right-5" />
      <form onSubmit={submit} noValidate className="m-auto w-full max-w-sm">
        <div className="mb-5 grid size-12 place-items-center rounded-panel bg-accent-soft text-accent">
          <FileCheck size={22} />
        </div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-2 mb-5 text-base leading-relaxed text-muted">
          {revised
            ? t('변경된 내용을 확인하고 동의하면 계속 이용할 수 있습니다.')
            : t('내용을 확인하고 동의하면 계속 이용할 수 있습니다.')}
        </p>
        <AgreementBoxes
          ref={boxes}
          items={due}
          agreed={agreed}
          onChange={(next) => {
            setAgreed(next)
            setError(null)
          }}
          error={error}
        />
        <Button type="submit" variant="primary" size="lg" className="mt-5 w-full" aria-busy={busy || undefined}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : t('동의하고 계속')}
        </Button>
        <Button variant="ghost" type="button" className="mt-2 w-full" onClick={() => void logout()}>
          {t('로그아웃')}
        </Button>
        <p className="mt-4 text-sm text-muted">{t('동의하지 않고 계정을 삭제하려면 관리자에게 요청하세요. 저장된 대화와 파일은 삭제하기 전까지 그대로 유지됩니다.')}</p>
      </form>
    </main>
  )
}
