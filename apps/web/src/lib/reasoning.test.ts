import { describe, expect, it } from 'vitest'
import { reasoningLine } from './reasoning'

const t = (s: string) => s

describe('reasoningLine', () => {
  it('names the chip and the level the writer was sent', () => {
    expect(reasoningLine({ mode: 'deep', effort: 'high' }, t)).toBe('깊게 · high')
    expect(reasoningLine({ mode: 'fast', effort: 'none' }, t)).toBe('빠르게 · 추론 끔')
    expect(reasoningLine({ mode: 'deep', effort: 'on' }, t)).toBe('깊게 · 추론 켬')
    expect(reasoningLine({ mode: 'auto', effort: 'default' }, t)).toBe('자동 · 모델 기본')
  })
  it('says so when the model could not do what the chip asked', () => {
    expect(reasoningLine({ mode: 'deep', effort: 'default', unsupported: true }, t)).toBe(
      '깊게 · 이 모델은 조절 불가',
    )
  })
})
