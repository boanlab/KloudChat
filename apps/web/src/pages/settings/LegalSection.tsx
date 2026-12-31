import { ExternalLink, TriangleAlert } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Markdown } from '@/components/chat/Markdown'
import { Badge, Button, ConfirmDialog, Field, Input, Modal, Tabs, Textarea } from '@/components/ui'
import { errorMessage, legalApi } from '@/lib/api'
import { blanksIn, formatDay, LEGAL_LABEL, LEGAL_STATE, type LegalEditor, type LegalKind, type LegalText } from '@/lib/legal'
import { useMarkUnsaved } from '@/lib/unsaved'
import { useT } from '@/lib/useT'
import { cn, formatDateTime } from '@/lib/utils'
import { useStore } from '@/store/useStore'

const USE: Record<LegalKind, string> = {
  privacy: '로그인 화면과 설정에 링크가 표시됩니다.',
  terms: '로그인 화면과 설정에 링크가 표시되고, 사용자는 동의해야 서비스를 이용할 수 있습니다.',
  collection: '사용자는 동의해야 서비스를 이용할 수 있습니다. 동의를 받지 않는 기관은 게시하지 않아도 됩니다.',
  ai: '로그인 화면과 설정에 링크가 표시됩니다.',
}

const TONE = { current: 'success', scheduled: 'accent', past: 'neutral', withdrawn: 'warn' } as const

const textOf = (doc: LegalEditor): LegalText => ({ bodyKo: doc.bodyKo, bodyEn: doc.bodyEn, effectiveOn: doc.effectiveOn })

/** 관리자 › 시스템 › 약관·안내: edit, preview, publish by version. */
export function LegalSection() {
  const t = useT()
  const refreshConfig = useStore((s) => s.refreshConfig)
  const [docs, setDocs] = useState<LegalEditor[] | null>(null)
  const [today, setToday] = useState('')
  const [edits, setEdits] = useState<Partial<Record<LegalKind, LegalText>>>({})
  const [kind, setKind] = useState<LegalKind>('privacy')
  const [lang, setLang] = useState<'ko' | 'en'>('ko')
  const [preview, setPreview] = useState(false)
  const [fills, setFills] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [said, setSaid] = useState<string | null>(null)
  const [asking, setAsking] = useState<'publish' | 'restart' | { withdraw: number } | null>(null)
  const [askAgain, setAskAgain] = useState(true)
  const [announce, setAnnounce] = useState(true)
  const [viewing, setViewing] = useState<LegalEditor['versions'][number] | null>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const found = await legalApi.editors()
      setDocs(found.documents)
      setToday(found.today)
    } catch (err) {
      setError(errorMessage(err, t('문서를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    }
  }, [t])
  useEffect(() => {
    void load()
  }, [load])
  useMarkUnsaved('system.legal', Object.keys(edits).length > 0)

  const doc = docs?.find((d) => d.kind === kind)
  if (!docs || !doc) {
    return error ? (
      <div className="space-y-3">
        <p role="alert" className="text-base text-danger">{error}</p>
        <Button onClick={() => void load()}>{t('다시 시도')}</Button>
      </div>
    ) : (
      <p className="text-base text-muted">{t('불러오는 중…')}</p>
    )
  }

  const text = edits[kind] ?? textOf(doc)
  const field = lang === 'ko' ? 'bodyKo' : 'bodyEn'
  const effectiveOn = text.effectiveOn ?? today
  const left = blanksIn(text[field])
  const other = blanksIn(text[lang === 'ko' ? 'bodyEn' : 'bodyKo'])
  const ready = text.bodyKo.trim() !== '' && !left.length && !other.length
  const unchanged = doc.source === 'published' && !edits[kind]
  const label = t(LEGAL_LABEL[kind])

  const edit = (patch: Partial<LegalText>) => {
    setSaid(null)
    setEdits((all) => ({ ...all, [kind]: { ...text, ...patch } }))
  }
  const forget = (which: LegalKind) => setEdits(({ [which]: _, ...rest }) => rest)
  const pick = (next: LegalKind) => {
    setKind(next)
    setPreview(false)
    setError(null)
    setSaid(null)
  }

  const run = async (work: () => Promise<LegalEditor>, done: string, keep = false) => {
    setBusy(true)
    setError(null)
    setSaid(null)
    setAsking(null)
    try {
      const saved = await work()
      setDocs((all) => (all ?? []).map((d) => (d.kind === saved.kind ? saved : d)))
      if (!keep) forget(saved.kind)
      setSaid(done)
      await refreshConfig()
    } catch (err) {
      setError(errorMessage(err, t('완료하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  const restart = async () => {
    setAsking(null)
    try {
      edit(await legalApi.starter(kind))
    } catch (err) {
      setError(errorMessage(err, t('문서를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    }
  }

  const filled = left.filter((blank) => fills[blank]?.trim())
  const fill = () =>
    edit({ [field]: filled.reduce((body, blank) => body.split(blank).join(fills[blank].trim()), text[field]) })

  const live = doc.versions.find((v) => v.state === 'current') ?? doc.versions.find((v) => v.state === 'scheduled')

  return (
    <div className="space-y-5">
      <Tabs
        tabs={docs.map((d) => ({ id: d.kind, label: t(LEGAL_LABEL[d.kind]) }))}
        value={kind}
        onChange={pick}
      />

      <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
        <Badge tone={live ? TONE[live.state] : 'neutral'}>{live ? t(LEGAL_STATE[live.state]) : t('게시 전')}</Badge>
        {live && <span>{t('버전 {n}').replace('{n}', String(live.version))} · {t('시행일')} {formatDay(live.effectiveOn)}</span>}
        {live && (
          <a href={`/legal/${kind}`} target="_blank" rel="noopener" className="inline-flex items-center gap-1 text-accent hover:underline">
            {t('공개 화면 보기')}
            <ExternalLink size={12} aria-hidden />
          </a>
        )}
        <span className="basis-full">{t(USE[kind])}</span>
      </div>

      {doc.source === 'starter' && !edits[kind] && (
        <p className="rounded-control border border-line bg-elevated px-3 py-2 text-sm text-muted">
          {t('제공된 초안입니다. 현재 정책 설정에 맞춰 작성되었으며 아직 공개되지 않았습니다. 기관의 개인정보 보호책임자나 법무 담당자의 검토를 받은 뒤 게시하세요.')}
        </p>
      )}

      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div role="radiogroup" aria-label={t('문서 언어')} className="flex gap-0.5 rounded-control bg-elevated p-0.5">
            {(['ko', 'en'] as const).map((l) => (
              <button
                key={l}
                type="button"
                role="radio"
                aria-checked={lang === l}
                onClick={() => setLang(l)}
                className={cn(
                  'h-7 rounded-[6px] px-3 text-sm focus-visible:outline-2 focus-visible:outline-accent',
                  lang === l ? 'bg-panel font-medium text-fg shadow-sm' : 'text-muted',
                )}
              >
                {l === 'ko' ? '한국어' : 'English'}
              </button>
            ))}
          </div>
          <Button size="sm" variant="ghost" aria-pressed={preview} onClick={() => setPreview((on) => !on)}>
            {preview ? t('편집') : t('미리보기')}
          </Button>
        </div>
        {preview ? (
          <div className="max-h-[32rem] overflow-y-auto rounded-control border border-line bg-panel p-4" data-testid="legal-preview">
            <Markdown>{text[field] || t('아직 작성한 내용이 없습니다.')}</Markdown>
          </div>
        ) : (
          <Textarea
            aria-label={t('{name} 본문').replace('{name}', label)}
            rows={22}
            maxLength={100_000}
            value={text[field]}
            disabled={busy}
            onChange={(e) => edit({ [field]: e.target.value })}
            className="font-mono text-sm"
          />
        )}
        <p className="text-sm text-faint">
          {lang === 'ko'
            ? t('제목은 ##, 목록은 -, 표는 | 로 작성합니다(Markdown).')
            : t('비워 두면 영어 화면에도 한국어 문서가 표시됩니다.')}
        </p>
      </div>

      {left.length > 0 && (
        <div className="rounded-control border border-line p-3">
          <p className="text-base font-medium">{t('채워야 할 항목')} <span className="text-muted tabular-nums">{left.length}</span></p>
          <p className="mb-2 text-sm text-muted">{t('입력한 항목이 본문에 모두 반영됩니다. 해당하지 않는 항목은 본문에서 지우세요.')}</p>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              fill()
            }}
          >
            <ul className="space-y-2">
              {left.map((blank) => (
                <li key={blank}>
                  <label className="flex items-center gap-2 max-sm:flex-col max-sm:items-stretch max-sm:gap-1">
                    <span className="w-56 shrink-0 text-sm max-sm:w-full">{blank.slice(1, -1)}</span>
                    <Input value={fills[blank] ?? ''} onChange={(e) => setFills((all) => ({ ...all, [blank]: e.target.value }))} />
                  </label>
                </li>
              ))}
            </ul>
            <Button type="submit" className="mt-3" disabled={busy || !filled.length}>{t('채우기')}</Button>
          </form>
        </div>
      )}
      {!left.length && other.length > 0 && (
        <p className="flex items-start gap-1.5 text-sm text-warn">
          <TriangleAlert size={14} className="mt-0.5 shrink-0" />
          {lang === 'ko'
            ? t('영어 문서에 채워야 할 항목이 있습니다. 영어 문서를 제공하지 않으려면 본문을 비우세요.')
            : t('한국어 문서에 채워야 할 항목이 있습니다.')}
        </p>
      )}

      <Field label={t('시행일')} hint={t('이용자에게 불리한 변경은 미리 알릴 수 있도록 시행일을 여유 있게 정하세요. 시행일 전까지는 이전 버전이 적용됩니다.')}>
        <div className="w-48">
          <Input type="date" value={effectiveOn} disabled={busy} onChange={(e) => edit({ effectiveOn: e.target.value || null })} />
        </div>
      </Field>

      {error && (
        <p role="alert" className="flex items-start gap-1.5 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-base text-danger">
          <TriangleAlert size={14} className="mt-0.5 shrink-0" />
          {error}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={busy || !edits[kind]} onClick={() => void run(() => legalApi.saveDraft(kind, text), t('초안을 저장했습니다.'))}>
          {t('초안으로 저장')}
        </Button>
        <Button
          variant="primary"
          disabled={busy || !ready || unchanged}
          title={!ready ? t('채워야 할 항목을 모두 채우면 게시할 수 있습니다.') : unchanged ? t('변경된 내용이 없습니다') : undefined}
          onClick={() => {
            setAskAgain(true)
            setAnnounce(true)
            setAsking('publish')
          }}
        >
          {t('게시')}
        </Button>
        <Button variant="ghost" disabled={busy} onClick={() => setAsking('restart')}>
          {t('제공된 초안 불러오기')}
        </Button>
        <span role="status" className="text-sm text-muted">
          {said ?? (doc.draftSavedAt && !edits[kind] ? t('초안 저장: {time}').replace('{time}', formatDateTime(doc.draftSavedAt)) : '')}
        </span>
      </div>

      {doc.versions.length > 0 && (
        <div>
          <h3 className="mb-2 text-base font-medium">{t('게시 이력')}</h3>
          <ul className="divide-y divide-line rounded-control border border-line">
            {doc.versions.map((v) => (
              <li key={v.version} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-base">
                <span className="font-medium">{t('버전 {n}').replace('{n}', String(v.version))}</span>
                <Badge tone={TONE[v.state]}>{t(LEGAL_STATE[v.state])}</Badge>
                <span className="min-w-0 flex-1 text-sm text-muted max-sm:order-last max-sm:basis-full">
                  {t('시행일')} {formatDay(v.effectiveOn)} · {t('게시일')} {formatDateTime(v.publishedAt)}
                  {doc.agree && !v.askAgain && ` · ${t('기존 사용자 동의 없음')}`}
                </span>
                <Button size="sm" variant="ghost" onClick={() => setViewing(v)}>{t('보기')}</Button>
                {v.state !== 'withdrawn' && (
                  <Button size="sm" variant="ghost" disabled={busy} onClick={() => setAsking({ withdraw: v.version })}>
                    {t('게시 중지')}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      <Modal
        open={viewing !== null}
        onClose={() => setViewing(null)}
        title={viewing ? `${label} · ${t('버전 {n}').replace('{n}', String(viewing.version))}` : label}
        width="max-w-3xl"
      >
        <Markdown>{viewing ? (lang === 'en' && viewing.bodyEn) || viewing.bodyKo : ''}</Markdown>
      </Modal>
      <Modal
        open={asking === 'publish'}
        onClose={() => setAsking(null)}
        title={t('이 문서를 게시할까요?')}
        description={t('로그인하지 않은 사람도 볼 수 있습니다. 게시한 버전은 수정할 수 없으며, 내용을 바꾸려면 새 버전을 게시합니다.')}
        footer={
          <div className="flex justify-end gap-2">
            <Button onClick={() => setAsking(null)}>{t('취소')}</Button>
            <Button variant="primary" onClick={() => void run(() => legalApi.publish(kind, { ...text, effectiveOn }, { askAgain, announce }), t('게시했습니다.'))}>
              {t('게시')}
            </Button>
          </div>
        }
      >
        <div className="space-y-3">
          {[
            ...(effectiveOn > today ? [{
              on: announce, set: setAnnounce, label: '공지사항으로 미리 알리기',
              note: '시행일 전날까지 모든 화면 위에 중요 공지로 표시합니다.',
            }] : []),
            ...(doc.agree ? [{
              on: askAgain, set: setAskAgain, label: '기존 사용자에게도 동의 받기',
              note: '시행일부터 다음에 로그인하거나 화면을 새로 열 때 동의를 요청합니다. 오타처럼 내용이 달라지지 않는 수정이면 끄세요.',
            }] : []),
          ].map(({ on, set, label: name, note }) => (
            <label key={name} className="flex cursor-pointer items-start gap-2.5">
              <input
                type="checkbox"
                checked={on}
                onChange={(e) => set(e.target.checked)}
                className="mt-1 size-4 shrink-0 accent-[var(--accent)]"
              />
              <span>
                <span className="text-base font-medium">{t(name)}</span>
                <span className="block text-sm text-muted">{t(note)}</span>
              </span>
            </label>
          ))}
        </div>
      </Modal>
      <ConfirmDialog
        open={asking === 'restart'}
        onClose={() => setAsking(null)}
        onConfirm={() => void restart()}
        title={t('제공된 초안을 불러올까요?')}
        description={t('편집 중인 한국어와 영어 본문이 초안으로 바뀝니다. 게시된 문서는 그대로 유지됩니다.')}
        confirmLabel={t('불러오기')}
      />
      <ConfirmDialog
        open={typeof asking === 'object' && asking !== null}
        onClose={() => setAsking(null)}
        onConfirm={() => {
          if (typeof asking === 'object' && asking) {
            const { withdraw } = asking
            void run(() => legalApi.withdraw(kind, withdraw), t('게시를 중지했습니다.'), true)
          }
        }}
        title={t('이 버전의 게시를 중지할까요?')}
        description={t('공개 화면에서 사라지고, 이전 버전이 있으면 그 버전이 다시 적용됩니다. 이력에는 남습니다.')}
        confirmLabel={t('게시 중지')}
      />
    </div>
  )
}
