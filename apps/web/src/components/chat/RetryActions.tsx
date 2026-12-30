import { ChevronDown, RotateCcw } from 'lucide-react'
import { Button, Dropdown, MenuItem, MenuLabel } from '@/components/ui'
import { useT } from '@/lib/useT'
import { usePhone } from '@/lib/useMediaQuery'
import { cn } from '@/lib/utils'
import { selfHosted } from '@/lib/localOnly'
import { useStore } from '@/store/useStore'
import type { SessionKind } from '@/types'

/** Retry a failed turn on the same model, or on another one for this turn only. */
export function RetryActions({
  sessionId,
  messageId,
  prompt,
  kind,
  label,
}: {
  sessionId: string
  /** The question's row; the rerun replaces its answer in place. */
  messageId: string
  prompt: string
  kind: SessionKind
  /** Button text; 「다시 시도」 under a failure, 「다시 생성」 under an answer. */
  label?: string
}) {
  const t = useT()
  // Under a finished answer a phone keeps to one line of icons.
  const quiet = usePhone() && label === '다시 생성'
  const send = useStore((s) => s.sendOrSay)
  const models = useStore((s) => s.models)
  const streaming = useStore((s) => !!s.running[sessionId])
  const sessions = useStore((s) => s.sessions)
  const session = sessions.find((s) => s.id === sessionId)
  const currentId = session?.model

  // an internal-only conversation offers internal models only, as the model picker does
  const usable = models.filter((m) => m.kinds.includes(kind) && (!session?.localOnly || selfHosted(m)))

  return (
    <span className={cn('flex shrink-0 items-center', quiet ? 'gap-0' : 'gap-1.5')}>
      <Button
        size="sm"
        variant={quiet ? 'ghost' : 'secondary'}
        disabled={streaming}
        aria-label={t(label ?? '다시 시도')}
        className={cn(quiet && 'w-8 px-0')}
        onClick={() => void send(sessionId, kind, prompt, { retryOf: messageId })}
      >
        <RotateCcw size={quiet ? 14 : 13} />
        {!quiet && t(label ?? '다시 시도')}
      </Button>
      {usable.length > 1 && (
        <Dropdown
          align="right"
          className="max-h-80 min-w-64"
          trigger={() => (
            <Button size="sm" variant="ghost" disabled={streaming} className={cn(quiet && 'px-1.5 text-faint')}>
              {t('다른 모델로')}
              <ChevronDown size={13} />
            </Button>
          )}
        >
          <MenuLabel>{t('이 요청만 다른 모델로 실행')}</MenuLabel>
          {usable.map((m) => (
            <MenuItem
              key={m.id}
              onClick={() => void send(sessionId, kind, prompt, { model: m.id, retryOf: messageId })}
              hint={m.id === currentId ? t('현재 모델') : undefined}
            >
              {m.label}
            </MenuItem>
          ))}
        </Dropdown>
      )}
    </span>
  )
}
