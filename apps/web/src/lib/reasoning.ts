import type { ReasoningMode, SessionKind, TurnReasoning } from '@/types'

/** The chip's three choices, in menu order. */
export const REASONING_MODES: readonly ReasoningMode[] = ['auto', 'fast', 'deep']

export const REASONING_LABEL: Record<ReasoningMode, string> = {
  auto: '자동',
  fast: '빠르게',
  deep: '깊게',
}

/** What each choice does. */
export const REASONING_HINT: Record<ReasoningMode, string> = {
  auto: '모델에 설정된 기본 추론 강도로 답변합니다.',
  fast: '추론을 끄거나 가장 낮은 강도로 답변합니다.',
  deep: '이 모델에서 가장 높은 추론 강도로 답변합니다.',
}

/** Where the chip shows: the surfaces whose composer sends a written turn. */
export function offersReasoning(kind: SessionKind): boolean {
  return kind === 'chat' || kind === 'report' || kind === 'slides'
}

/** 「깊게 · high」: the chip and the level the writer was sent, for the answer's line. */
export function reasoningLine(reasoning: TurnReasoning, t: (s: string) => string): string {
  const mode = t(REASONING_LABEL[reasoning.mode] ?? reasoning.mode)
  if (reasoning.unsupported) return `${mode} · ${t('이 모델은 조절 불가')}`
  const effort =
    reasoning.effort === 'default'
      ? t('모델 기본')
      : reasoning.effort === 'none'
        ? t('추론 끔')
        : reasoning.effort === 'on'
          ? t('추론 켬')
          : reasoning.effort
  return `${mode} · ${effort}`
}
