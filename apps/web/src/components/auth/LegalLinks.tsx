import { LEGAL_LABEL, type LegalLink } from '@/lib/legal'
import { useT } from '@/lib/useT'
import { cn } from '@/lib/utils'

/** Published terms and notices; a new tab, so a half-filled form stays. */
export function LegalLinks({ items, className }: { items: LegalLink[]; className?: string }) {
  const t = useT()
  // The collection notice belongs to sign-up, which links to it beside its box.
  const shown = items.filter(({ kind }) => kind !== 'collection')
  if (!shown.length) return null
  return (
    <nav aria-label={t('약관과 안내')} className={cn('flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted', className)}>
      {shown.map(({ kind }) => (
        <a
          key={kind}
          href={`/legal/${kind}`}
          target="_blank"
          rel="noopener"
          className={cn('py-1 hover:text-fg hover:underline', kind === 'privacy' && 'font-medium text-fg')}
        >
          {t(LEGAL_LABEL[kind])}
        </a>
      ))}
    </nav>
  )
}
