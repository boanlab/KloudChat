import { Bot, Check, Globe, Loader2, Lock, MessageCircle, Plus } from 'lucide-react'
import { createElement, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { PickBox } from '@/components/ui/BulkSelect'
import { kindMeta } from '@/lib/kinds'
import { shareBadge } from '@/lib/publishing'
import { useT } from '@/lib/useT'
import { cn } from '@/lib/utils'
import { STATUS_LABEL, itemMeta, type HubItem } from './hubItems'
import { itemIcon } from './itemIcons'

/** Keyword icon tile, tinted with the agent's color if any. */
export function ItemIconTile({ item, size = 'md' }: { item: HubItem; size?: 'md' | 'lg' }) {
  const t = useT()
  const icon = itemIcon(item.type, `${item.name} ${t(item.name)} ${item.summary}`, item.surfaces)
  return (
    <span
      aria-hidden
      className={cn(
        'grid shrink-0 place-items-center rounded-card border border-line bg-elevated text-muted',
        size === 'lg' ? 'size-14' : 'size-11',
      )}
      style={item.color ? { color: item.color, background: `color-mix(in srgb, ${item.color} 10%, transparent)` } : undefined}
    >
      {createElement(icon, { size: size === 'lg' ? 24 : 19, strokeWidth: 1.75 })}
    </span>
  )
}

const pillTone = {
  on: 'border-success/25 bg-success/10 text-success',
  off: 'border-line bg-elevated text-muted',
  draft: 'border-warn/25 bg-warn/10 text-warn',
  review: 'border-accent/25 bg-accent-soft text-accent',
} as const

function StatusPill({ item }: { item: HubItem }) {
  const t = useT()
  return (
    <span
      className={cn(
        'inline-flex h-7 shrink-0 items-center rounded-full border px-2.5 text-xs font-medium whitespace-nowrap',
        pillTone[item.status],
      )}
    >
      {t(STATUS_LABEL[item.status])}
    </span>
  )
}

/** Hub card: whole card opens the item; buttons act on it. */
export function ItemCard({
  item,
  view,
  onTry,
  onAdd,
  picking,
  picked,
  onPick,
}: {
  item: HubItem
  view: 'mine' | 'explore'
  onTry: (item: HubItem) => Promise<void>
  onAdd?: (item: HubItem) => Promise<void>
  picking?: boolean
  picked?: boolean
  onPick?: (item: HubItem) => void
}) {
  const t = useT()
  const navigate = useNavigate()
  const [busy, setBusy] = useState<'try' | 'add' | null>(null)
  const [lockOpen, setLockOpen] = useState(false)
  const name = t(item.name)
  const open = () => {
    if (item.to) navigate(item.to)
  }
  // Surface glyphs, only when not for every surface.
  const writing = item.surfaces.filter((k) => k === 'report' || k === 'slides')
  const glyphs = writing.length === 2 && item.surfaces.includes('chat') ? [] : writing

  return (
    <div
      data-testid="item-card"
      data-item={item.key}
      className={cn(
        'group relative flex min-w-0 items-start gap-3 rounded-card border bg-panel p-4 transition-colors hover:border-line-strong max-sm:flex-wrap max-sm:p-3 border-line',
        item.to && 'cursor-pointer',
      )}
      onClick={open}
    >
      {picking && item.deletable && onPick && (
        <PickBox
          checked={!!picked}
          onChange={() => onPick(item)}
          label={t('{name} 선택').replace('{name}', name)}
          className="-ml-1"
        />
      )}
      <ItemIconTile item={item} />
      <div className="min-w-0 flex-1">
        {/* Name is the card's link for keyboard and screen readers. */}
        <p className="flex min-w-0 items-center gap-1.5">
          <button
            type="button"
            className="min-w-0 truncate text-left text-md font-medium text-fg focus-visible:outline-2 focus-visible:outline-accent"
            onClick={(e) => {
              e.stopPropagation()
              open()
            }}
          >
            {name}
          </button>
          {glyphs.map((k) => {
            const Glyph = kindMeta[k].icon
            return (
              <span key={k} title={t(kindMeta[k].label)} className="shrink-0 text-faint">
                <Glyph size={12} aria-label={t(kindMeta[k].label)} />
              </span>
            )
          })}
        </p>
        {item.summary && <p className="mt-0.5 line-clamp-2 text-base text-muted" title={t(item.summary)}>{t(item.summary)}</p>}
        <p className="mt-1 flex flex-wrap items-center gap-x-1.5 text-sm text-faint">
          <span>{itemMeta(item, view, t)}</span>
          {/* Phone: status here, name keeps the width. */}
          {view === 'mine' && (
            <span className={cn('rounded-full border px-1.5 text-xs sm:hidden', pillTone[item.status])}>
              {t(STATUS_LABEL[item.status])}
            </span>
          )}
          {item.hidden && (
            <span className="rounded-full border border-line px-1.5 text-xs text-muted" data-testid="item-hidden">
              {t('숨김')}
            </span>
          )}
          {view === 'mine' && item.agent?.publication && (
            <Link
              to={`/customize/publications/${item.agent.publication.id}`}
              onClick={(e) => e.stopPropagation()}
              data-testid="item-share-badge"
              title={t('공유 관리 화면으로 이동')}
              className={cn(
                'inline-flex items-center rounded-full border px-1.5 text-xs hover:underline',
                item.agent.publication.reviewState === 'pending' ? pillTone.review : pillTone.on,
              )}
            >
              {shareBadge(item.agent.publication, t)}
            </Link>
          )}
          {item.shared && view === 'mine' && (
            <span className="inline-flex items-center gap-0.5 text-success">
              <Globe size={11} aria-hidden />
              {t('공유됨')}
            </span>
          )}
        </p>
      </div>
      {/* Phone: a row of its own under the name, buttons with their words. */}
      <div className="flex shrink-0 items-center gap-1.5 max-sm:w-full max-sm:flex-wrap max-sm:justify-end" onClick={(e) => e.stopPropagation()}>
        <button
          type="button"
          aria-label={t('{name} 바로 사용').replace('{name}', name)}
          title={t('새 대화에서 바로 사용합니다.')}
          disabled={busy !== null}
          onClick={async () => {
            setBusy('try')
            try {
              await onTry(item)
            } finally {
              setBusy(null)
            }
          }}
          className="inline-flex h-8 items-center gap-1.5 rounded-control border border-line bg-panel px-2.5 text-sm whitespace-nowrap font-medium text-fg transition-colors hover:bg-elevated disabled:opacity-50"
        >
          {busy === 'try' ? <Loader2 size={14} className="animate-spin" /> : <MessageCircle size={14} />}
          <span>{t('지금 사용')}</span>
        </button>
        {item.type === 'skill' && (
          <button
            type="button"
            aria-label={t('{name} 스킬로 에이전트 만들기').replace('{name}', name)}
            title={t('이 스킬로 에이전트 만들기')}
            data-testid="skill-make-agent"
            onClick={() => navigate(`/customize/agents/new?from=skill:${item.id}`)}
            className="flex h-8 min-w-8 items-center justify-center gap-1.5 whitespace-nowrap rounded-control border border-line bg-panel text-sm text-fg transition-colors hover:bg-elevated max-sm:px-2.5"
          >
            <Bot size={15} aria-hidden />
            <span className="sm:hidden">{t('에이전트로')}</span>
          </button>
        )}
        {view === 'explore' && onAdd ? (
          item.added ? (
            <span
              title={t('이미 내 항목에 있습니다.')}
              aria-label={t('{name} 추가됨').replace('{name}', name)}
              className="flex h-8 min-w-8 items-center justify-center gap-1.5 whitespace-nowrap rounded-control border border-line text-sm text-success max-sm:px-2.5"
            >
              <Check size={15} aria-hidden />
              <span className="sm:hidden">{t('추가됨')}</span>
            </span>
          ) : item.bot && !item.bot.copyable ? (
            // Locked bot: answers on its page only; no copy, no instructions. The reason opens by
            // keyboard and touch too, not only on hover.
            <span className="relative">
              <button
                type="button"
                title={t('만든 사람이 복사를 허용하지 않아 바로 사용만 할 수 있습니다.')}
                aria-label={t('{name} 복사할 수 없음').replace('{name}', name)}
                aria-expanded={lockOpen}
                aria-controls={lockOpen ? `lock-${item.key}` : undefined}
                data-testid="bot-copy-locked"
                onClick={(e) => {
                  e.stopPropagation()
                  setLockOpen((v) => !v)
                }}
                onBlur={() => setLockOpen(false)}
                onKeyDown={(e) => {
                  if (e.key === 'Escape' && lockOpen) {
                    e.stopPropagation()
                    setLockOpen(false)
                  }
                }}
                className="flex h-8 min-w-8 items-center justify-center gap-1.5 whitespace-nowrap rounded-control border border-line text-sm text-faint hover:bg-elevated max-sm:px-2.5"
              >
                <Lock size={14} aria-hidden />
                <span className="sm:hidden">{t('복사할 수 없음')}</span>
              </button>
              {lockOpen && (
                <span
                  id={`lock-${item.key}`}
                  role="note"
                  data-testid="bot-copy-locked-reason"
                  className="absolute top-full right-0 z-20 mt-1 w-56 rounded-control border border-line bg-panel px-3 py-2 text-sm text-fg shadow-float"
                >
                  {t('만든 사람이 복사를 허용하지 않아 바로 사용만 할 수 있습니다.')}
                </span>
              )}
            </span>
          ) : (
            <button
              type="button"
              aria-label={t('{name} 추가').replace('{name}', name)}
              title={t('내 항목에 추가합니다.')}
              disabled={busy !== null}
              onClick={async () => {
                setBusy('add')
                try {
                  await onAdd(item)
                } finally {
                  setBusy(null)
                }
              }}
              className="flex h-8 min-w-8 items-center justify-center gap-1.5 whitespace-nowrap rounded-control border border-line bg-panel text-sm text-fg transition-colors hover:bg-elevated disabled:opacity-50 max-sm:px-2.5"
            >
              {busy === 'add' ? <Loader2 size={14} className="animate-spin" /> : <Plus size={15} />}
              <span className="sm:hidden">{t('추가')}</span>
            </button>
          )
        ) : (
          view === 'mine' && <span className="max-sm:hidden"><StatusPill item={item} /></span>
        )}
      </div>
    </div>
  )
}
