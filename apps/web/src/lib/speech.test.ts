import { describe, expect, it } from 'vitest'
import { speakableText } from './speech'
import { Vad } from './vad'

describe('speakableText', () => {
  it('drops markup, links, citations and tables', () => {
    expect(speakableText('## 제목')).toBe('제목')
    expect(speakableText('**신청 기간**은 10월 14일부터입니다.[1][2]')).toBe('신청 기간은 시월 십사일부터입니다.')
    expect(speakableText('[공고문](https://example.com/a) 참고')).toBe('공고문 참고')
    expect(speakableText('| 항목 | 내용 |\n| --- | --- |\n| 규모 | 2억 원 |')).toBe('')
    expect(speakableText('1. 첫째\n- 둘째')).toBe('첫째 둘째')
    expect(speakableText('`npm test`를 실행하세요 https://x.test/y')).toBe('npm test를 실행하세요')
  })
})

describe('Vad', () => {
  const frames = (v: Vad, rms: number, n: number, ms = 128) =>
    Array.from({ length: n }, () => v.feed(rms, ms))

  it('starts after steady loud frames and ends after a second of quiet', () => {
    const v = new Vad()
    expect(frames(v, 0.001, 5)).toEqual([null, null, null, null, null])
    const loud = frames(v, 0.2, 3)
    expect(loud).toContain('start')
    const tail = frames(v, 0.001, 12)
    expect(tail.filter((e) => e === 'end')).toHaveLength(1)
    expect(v.speaking).toBe(false)
  })

  it('ignores a single loud frame and asks for more while the app itself is playing', () => {
    const v = new Vad()
    expect(frames(v, 0.2, 1)).toEqual([null])
    expect(frames(v, 0.001, 2)).toEqual([null, null])
    const loud = frames(v, 0.03, 4)
    expect(loud).toContain('start')
    const w = new Vad()
    expect(Array.from({ length: 4 }, () => w.feed(0.03, 128, 2.5))).toEqual([null, null, null, null])
  })

  it('ends an utterance that never goes quiet', () => {
    const v = new Vad()
    const events = frames(v, 0.2, 260)
    expect(events).toContain('start')
    expect(events).toContain('end')
  })
})
