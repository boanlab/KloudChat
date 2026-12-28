import { Loader2, Pause, Play, Square, Volume2 } from 'lucide-react'
import { useEffect } from 'react'
import { Button } from '@/components/ui'
import { pauseReading, readingKey, readPieces, resumeReading, startReading, stopReading, useReadState, type ReadUnit } from '@/lib/readAloud'
import { useSpeechModel, voiceFor } from '@/lib/speechModel'
import { useVoiceMode } from '@/lib/voiceSession'
import { cn } from '@/lib/utils'
import { useT } from '@/lib/useT'

/** 「읽어 주기」 with the self-hosted voice; `units` read at press time, `onAt` follows the reading.
 * Hidden during a voice conversation and where no self-hosted voice exists. */
export function ReadAloudButton({
  id,
  units,
  onAt,
  onEnd,
  className,
  compact = false,
}: {
  /** One per readable thing: the button that owns the reading is the one that shows 멈춤. */
  id: string
  units: () => ReadUnit[]
  onAt?: (at: string) => void
  /** The reading ended or was stopped. */
  onEnd?: () => void
  className?: string
  /** Icon only, with the progress as a number (a narrow header). */
  compact?: boolean
}) {
  const t = useT()
  const model = useSpeechModel()
  const voiceMode = useVoiceMode()
  const reading = useReadState()
  const mine = reading.key === id
  const active = mine && reading.status !== 'idle'

  // A voice conversation starting, or this button going away, ends its reading.
  useEffect(() => {
    if (voiceMode && mine) stopReading()
  }, [voiceMode, mine])
  useEffect(
    () => () => {
      if (readingKey() === id) stopReading()
    },
    [id],
  )

  if (!model || voiceMode) return null

  const begin = () => {
    const { pieces, cut } = readPieces(units())
    if (!pieces.length) return
    startReading(id, pieces, { voice: voiceFor(model), cut, onAt, onEnd })
  }

  const problems: Record<string, string> = {
    limit: t('읽기 요청이 많습니다. 잠시 뒤 다시 시도하세요.'),
    credits: t('크레딧이 부족해 음성으로 읽을 수 없습니다.'),
    unavailable: t('읽기에 사용할 음성 모델이 준비되지 않았습니다.'),
    playback: t('소리를 재생하지 못했습니다. 화면을 한 번 누른 뒤 다시 시도하세요.'),
    failed: t('음성을 생성하지 못했습니다.'),
  }
  const status =
    mine && reading.problem
      ? problems[reading.problem]
      : active && reading.status === 'paused'
          ? t('일시 중지됨')
          : active && reading.cut
            ? t('앞부분만 읽습니다')
            : ''
  const progress = active && reading.total > 1 ? `${reading.index + 1}/${reading.total}` : ''

  return (
    <span className={cn('inline-flex flex-wrap items-center gap-0.5', className)} data-testid="read-aloud">
      <Button
        variant="ghost"
        size="icon"
        aria-label={active ? t('읽기 중지') : t('읽어 주기')}
        title={active ? t('읽기 중지') : t('답변을 음성으로 읽습니다. 화면의 글은 바뀌지 않습니다.')}
        onClick={() => (active ? stopReading() : begin())}
      >
        {active ? (
          reading.status === 'loading' ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Square size={13} />
        ) : (
          <Volume2 size={14} />
        )}
      </Button>
      {active && (reading.status === 'playing' || reading.status === 'paused') && (
        <Button
          variant="ghost"
          size="icon"
          aria-label={reading.status === 'paused' ? t('이어서 읽기') : t('일시 중지')}
          onClick={() => (reading.status === 'paused' ? resumeReading() : pauseReading())}
        >
          {reading.status === 'paused' ? <Play size={14} /> : <Pause size={14} />}
        </Button>
      )}
      {(progress || status) && (
        <span
          role={mine && reading.problem ? 'alert' : 'status'}
          aria-live={mine && reading.problem ? 'assertive' : 'polite'}
          className={cn('px-1 text-xs tabular-nums', mine && reading.problem ? 'text-danger' : 'text-muted')}
          data-testid="read-aloud-status"
        >
          {[progress, !compact && active && reading.label ? reading.label : '', status].filter(Boolean).join(' · ')}
        </span>
      )}
    </span>
  )
}
