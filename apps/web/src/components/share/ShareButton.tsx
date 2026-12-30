import { Check, Copy, Globe, Link2, Loader2, MapPin, Share2, Trash2, Users } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Badge, Button, Field, Input, Modal } from '@/components/ui'
import { errorMessage, sharesApi, type ShareRow, type ShareViewRow } from '@/lib/api'
import { browserName, cn, serviceTimeZone } from '@/lib/utils'
import type { Session } from '@/types'
import { copyText } from '@/lib/clipboard'
import { currentLocale } from '@/lib/i18n'
import { useT } from '@/lib/useT'

type Scope = 'workspace' | 'link'

const options: { id: Scope; label: string; description: string; icon: typeof Users }[] = [
  {
    id: 'workspace',
    // `workspace`: any signed-in account; no membership roster.
    label: '계정이 있는 사람',
    description: '로그인한 사람은 누구나 열 수 있습니다.',
    icon: Users,
  },
  {
    id: 'link',
    label: '링크를 아는 사람',
    description: '계정 없이 누구나 볼 수 있습니다.',
    icon: Link2,
  },
]

const sharedState: Record<Scope, { label: string; title: string; tone: 'accent' | 'warn' }> = {
  workspace: {
    label: '공유 중',
    title: '이 서비스에 로그인한 사람은 누구나 이 대화를 열 수 있습니다.',
    tone: 'accent',
  },
  link: {
    label: '링크로 공유 중',
    title: '링크를 아는 사람은 누구나 계정 없이 이 대화를 볼 수 있습니다.',
    tone: 'warn',
  },
}

/** Read-only session sharing; with `artifact`, shares that one result only and the caller's menu opens it via `open`. */
export function ShareButton({
  session,
  artifact,
  open: asked,
  onClose,
}: {
  session?: Session
  artifact?: { id: string; title: string }
  open?: boolean
  onClose?: () => void
}) {
  const t = useT()
  const [shown, setOpen] = useState(false)
  const open = artifact ? !!asked : shown
  const close = () => (artifact ? onClose?.() : setOpen(false))
  const mine = (r: ShareRow) =>
    artifact ? r.artifactId === artifact.id : r.sessionId === session?.id
  const [scope, setScope] = useState<Scope>('workspace')
  const [share, setShare] = useState<ShareRow | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // The list did not load: whether a link exists is unknown, so none is made until it does.
  const [listFailed, setListFailed] = useState(false)

  const url = share ? `${window.location.origin}/share/${share.token}` : ''

  // Fetched on mount: badge right before the dialog opens. An artifact's has no badge.
  useEffect(() => {
    if (artifact) return
    let live = true
    setShare(null)
    void sharesApi
      .list()
      .then((rows) => {
        if (!live) return
        setShare(rows.find(mine) ?? null)
        setListFailed(false)
      })
      .catch(() => live && setListFailed(true))
    return () => {
      live = false
    }
    // `mine` follows the target's id.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.id, artifact?.id])

  const load = async () => {
    setOpen(true)
    setError(null)
    try {
      const rows = await sharesApi.list()
      setShare(rows.find(mine) ?? null)
      setListFailed(false)
    } catch {
      // Last known state stays; the dialog says it may be out of date.
      setListFailed(true)
    }
  }

  // The menu opened the artifact's dialog: the current link, as the button's click reads it.
  useEffect(() => {
    if (!artifact || !asked) return
    setShare(null)
    void load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [artifact?.id, asked])

  const create = async () => {
    setBusy(true)
    setError(null)
    try {
      const target = artifact ? { artifactId: artifact.id } : { sessionId: session?.id }
      setShare(await sharesApi.create({ ...target, scope }))
    } catch (err) {
      setError(errorMessage(err, t('링크를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  const revoke = async () => {
    if (!share) return
    setBusy(true)
    setError(null)
    try {
      await sharesApi.revoke(share.id)
      setShare(null)
    } catch (err) {
      setError(errorMessage(err, t('링크를 철회하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      {!artifact && share && (
        <Badge tone={sharedState[share.scope].tone} title={t(sharedState[share.scope].title)}>
          {share.scope === 'link' ? <Globe size={10} /> : <Users size={10} />}
          {t(sharedState[share.scope].label)}
        </Badge>
      )}
      {!artifact && (
        <Button size="sm" onClick={() => void load()} aria-label={t('공유')} className="max-sm:border-transparent! max-sm:bg-transparent!">
          <Share2 size={14} />
          {t('공유')}
        </Button>
      )}

      <Modal
        open={open}
        onClose={close}
        title={artifact ? t('이 아티팩트만 공유') : t('공유')}
        description={artifact?.title ?? session?.title}
        footer={<Button variant="primary" onClick={close}>{t('완료')}</Button>}
      >
        <p className="text-sm text-muted">
          {artifact
            ? t('대화는 제외하고 이 아티팩트만 표시됩니다. 공유한 뒤 수정한 내용도 링크에 반영됩니다.')
            : t('공유한 뒤에 나눈 대화도 링크에 계속 표시됩니다. 더 이상 공유하지 않으려면 링크를 철회하세요.')}
        </p>
        {listFailed && (
          <p
            role="alert"
            className="flex flex-wrap items-center gap-x-2 text-sm text-danger"
            data-testid="share-list-failed"
          >
            {t('공유 상태를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')}
            <button
              type="button"
              className="text-accent underline hover:no-underline"
              onClick={() => void load()}
            >
              {t('다시 시도')}
            </button>
          </p>
        )}
        {share ? (
          <>
            <Field label={t('공유 링크')}>
              <div className="flex gap-2">
                <Input readOnly value={url} className="font-mono text-sm" aria-label={t('공유 링크')} />
                <Button
                  onClick={async () => {
                    if (!(await copyText(url))) return
                    setCopied(true)
                    setTimeout(() => setCopied(false), 1500)
                  }}
                >
                  {copied ? <Check size={14} /> : <Copy size={14} />}
                  {copied ? t('복사됨') : t('복사')}
                </Button>
              </div>
            </Field>
            <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
              <Badge tone={share.scope === 'link' ? 'warn' : 'neutral'}>
                {share.scope === 'link' ? <Globe size={10} /> : <Users size={10} />}
                {share.scope === 'link' ? t('계정 없이 열람 가능') : t('계정 필요')}
              </Badge>
              <span>{t.n('{n}회 열람', share.views)}</span>
              <span className="text-faint">
                {artifact
                  ? t('이 아티팩트만 표시됩니다. 대화, 프로젝트 파일, 메모리는 포함되지 않습니다.')
                  : t('대화와 아티팩트만 표시됩니다. 프로젝트 파일과 메모리는 포함되지 않습니다.')}
              </span>
            </div>
            <ShareViews shareId={share.id} />
            {error && <p role="alert" className="text-sm text-danger">{error}</p>}
            <Button variant="danger" size="sm" disabled={busy} onClick={() => void revoke()}>
              {busy ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}
              {t('링크 철회')}
            </Button>
          </>
        ) : (
          <>
            <div className="space-y-1.5">
              {options.map((o) => {
                const Icon = o.icon
                const active = scope === o.id
                return (
                  <button
                    key={o.id}
                    onClick={() => setScope(o.id)}
                    aria-pressed={active}
                    className={cn(
                      'flex w-full items-start gap-2.5 rounded-card border p-3 text-left transition-colors',
                      active
                        ? 'border-accent bg-accent-soft'
                        : 'border-line hover:bg-elevated',
                    )}
                  >
                    <Icon size={15} className={cn('mt-0.5 shrink-0', active && 'text-accent')} />
                    <span className="min-w-0 flex-1">
                      <span className="block text-base font-medium">{t(o.label)}</span>
                      <span className="block text-sm text-muted">{t(o.description)}</span>
                    </span>
                  </button>
                )
              })}
            </div>
            {error && <p role="alert" className="text-sm text-danger">{error}</p>}
            <Button variant="primary" disabled={busy || listFailed} onClick={() => void create()}>
              {busy && <Loader2 size={13} className="animate-spin" />}
              {t('링크 만들기')}
            </Button>
          </>
        )}
      </Modal>
    </>
  )
}

/** Link visitors: name if signed in, else IP. */
function ShareViews({ shareId }: { shareId: string }) {
  const t = useT()
  const [rows, setRows] = useState<ShareViewRow[] | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let live = true
    setRows(null)
    setFailed(false)
    void sharesApi
      .views(shareId)
      .then((r) => live && setRows(r))
      .catch(() => live && setFailed(true))
    return () => {
      live = false
    }
  }, [shareId])

  if (failed) return <p className="text-sm text-muted">{t('열람 기록을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')}</p>
  if (rows === null) return <Loader2 size={14} className="animate-spin text-faint" />
  if (rows.length === 0) {
    return <p className="text-sm text-muted">{t('아직 열람한 사람이 없습니다.')}</p>
  }

  const when = (iso: string) =>
    new Date(iso).toLocaleString(currentLocale(), {
      month: 'numeric',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      timeZone: serviceTimeZone(),
    })

  return (
    <Field label={t('열람 기록')}>
      <ul className="divide-y divide-line rounded-card border border-line">
        {rows.map((v) => {
          const browser = browserName(v.userAgent)
          return (
            <li key={v.id} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 px-3 py-2">
              <span className="text-base font-medium">
                {v.name || v.email || t('계정 없는 방문자')}
              </span>
              {v.name && v.email && <span className="text-sm text-muted">{v.email}</span>}
              <span className="ml-auto text-sm text-faint tabular-nums">
                {when(v.lastAt)}
                {v.opens > 1 && ` · ${t.n('{n}회', v.opens)}`}
              </span>
              <span className="flex w-full flex-wrap items-center gap-x-2 text-sm text-muted">
                {v.region && (
                  <span className="inline-flex items-center gap-1">
                    <MapPin size={11} className="text-faint" />
                    {t(v.region)}
                  </span>
                )}
                {browser && <span title={v.userAgent}>{browser}</span>}
                <span className="font-mono text-faint tabular-nums">
                  {v.ip || t('주소 없음')}
                </span>
              </span>
            </li>
          )
        })}
      </ul>
    </Field>
  )
}
