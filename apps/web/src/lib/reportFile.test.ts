import { describe, expect, it } from 'vitest'
import { reportFile } from './reportFile'

describe('a new report file', () => {
  it('keeps the plan pick of 한글 or Word', () => {
    expect(reportFile('hwp')).toBe('hwp')
    expect(reportFile('docx')).toBe('docx')
  })

  it('reads a legacy web plan or no pick as 한글', () => {
    for (const legacy of ['web', null, undefined, 'deck']) expect(reportFile(legacy)).toBe('hwp')
  })
})
