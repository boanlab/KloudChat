import type { Ref } from 'react'
import { LEGAL_LABEL, type Agreed, type LegalLink } from '@/lib/legal'
import { useT } from '@/lib/useT'

/** One required box per document, each beside a link to its text (a new tab). */
export function AgreementBoxes({
  ref,
  items,
  agreed,
  onChange,
  error,
}: {
  ref?: Ref<HTMLFieldSetElement>
  items: Pick<LegalLink, 'kind' | 'version'>[]
  agreed: Agreed
  onChange: (agreed: Agreed) => void
  error: string | null
}) {
  const t = useT()
  return (
    <fieldset ref={ref} className="space-y-1.5" aria-describedby={error ? 'agree-error' : undefined}>
      <legend className="sr-only">{t('약관 동의')}</legend>
      {items.map(({ kind, version }) => (
        <div key={kind} className="flex items-start gap-2 text-base">
          <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-2">
            <input
              type="checkbox"
              aria-required
              checked={agreed[kind] === version}
              onChange={(e) => onChange({ ...agreed, [kind]: e.target.checked ? version : undefined })}
              className="mt-1 size-4 shrink-0 accent-[var(--accent)]"
            />
            <span>{kind === 'terms' ? t('이용약관에 동의합니다. (필수)') : t('개인정보 수집·이용에 동의합니다. (필수)')}</span>
          </label>
          <a
            href={`/legal/${kind}`}
            target="_blank"
            rel="noopener"
            aria-label={t('{name} 보기').replace('{name}', t(LEGAL_LABEL[kind]))}
            className="shrink-0 text-sm leading-6 text-muted underline hover:text-fg"
          >
            {t('보기')}
          </a>
        </div>
      ))}
      {error && (
        <p id="agree-error" role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </fieldset>
  )
}
