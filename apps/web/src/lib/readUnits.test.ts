import { describe, expect, it } from 'vitest'
import { answerUnits, documentUnits } from './readUnits'

describe('what 읽어 주기 reads', () => {
  it('reads a chat answer as it is written', () => {
    expect(answerUnits('안녕하세요.')).toEqual([{ text: '안녕하세요.' }])
  })

  it('turns a document’s text lines into paragraphs', () => {
    expect(documentUnits('계획서', '첫 줄\n\n\n둘째 줄\n')).toEqual([
      { label: '계획서', heading: '계획서', text: '첫 줄\n\n둘째 줄' },
    ])
    expect(documentUnits('빈 문서', '  \n ')).toEqual([])
  })
})
