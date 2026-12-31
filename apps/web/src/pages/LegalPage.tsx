import { Loader2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Markdown } from '@/components/chat/Markdown'
import { ThemeToggle } from '@/components/layout/ThemeToggle'
import { Button, Select } from '@/components/ui'
import { ApiError, legalApi } from '@/lib/api'
import { formatDay, LEGAL_LABEL, LEGAL_STATE, type LegalDocument, type LegalKind } from '@/lib/legal'
import { usePageTitle } from '@/lib/pageTitle'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'

/** One published document, open to anyone. */
export function LegalPage() {
  const t = useT()
  const lang = useStore((s) => s.lang)
  const { kind = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const version = params.get('version')
  const [doc, setDoc] = useState<LegalDocument | null>(null)
  const [error, setError] = useState<'gone' | 'failed' | null>(null)
  const [attempt, setAttempt] = useState(0)
  const known = kind in LEGAL_LABEL
  const title = known ? t(LEGAL_LABEL[kind as LegalKind]) : t('페이지를 찾을 수 없습니다')
  usePageTitle(title)

  useEffect(() => {
    if (!known) return
    let live = true
    setError(null)
    legalApi
      .read(kind as LegalKind, version)
      .then((found) => live && setDoc(found))
      .catch((err) => live && setError(err instanceof ApiError && [404, 422].includes(err.status) ? 'gone' : 'failed'))
    return () => {
      live = false
    }
  }, [kind, known, version, attempt])

  const english = lang === 'en'
  const body = doc ? (english && doc.bodyEn) || doc.bodyKo : ''

  return (
    <div className="h-full overflow-y-auto bg-bg text-fg">
      <main className="mx-auto w-full max-w-3xl px-5 py-8 sm:py-12">
        <div className="mb-6 flex items-center justify-between gap-3">
          <Link to="/" className="text-sm text-muted hover:text-fg hover:underline">
            {t('서비스로 이동')}
          </Link>
          <ThemeToggle />
        </div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>

        {!known || error === 'gone' ? (
          <p className="mt-3 text-base text-muted">{t('게시된 문서가 없습니다.')}</p>
        ) : error === 'failed' ? (
          <div className="mt-3 space-y-3">
            <p role="alert" className="text-base text-muted">{t('문서를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')}</p>
            <Button onClick={() => setAttempt((n) => n + 1)}>{t('다시 시도')}</Button>
          </div>
        ) : !doc ? (
          <Loader2 size={18} className="mt-6 animate-spin text-muted" aria-label={t('불러오는 중…')} />
        ) : (
          <>
            <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-muted">
              <span>
                {t('시행일')} {formatDay(doc.effectiveOn)}
                {doc.state !== 'current' && ` · ${t(LEGAL_STATE[doc.state])}`}
              </span>
              {doc.versions.length > 1 && (
                <div className="w-64 max-w-full">
                  <Select
                    aria-label={t('버전 선택')}
                    value={String(doc.version)}
                    onChange={(e) => setParams({ version: e.target.value }, { replace: true })}
                  >
                    {doc.versions.map((v) => (
                      <option key={v.version} value={v.version}>
                        {formatDay(v.effectiveOn)} · {t(LEGAL_STATE[v.state])}
                      </option>
                    ))}
                  </Select>
                </div>
              )}
            </div>
            {english && !doc.bodyEn && (
              <p className="mt-4 text-sm text-muted">{t('이 문서는 한국어로만 제공됩니다.')}</p>
            )}
            <Markdown className="mt-6">{body}</Markdown>
          </>
        )}
      </main>
    </div>
  )
}
