import { describe, expect, it } from 'vitest'
import { followServer } from './useServerValue'

describe('followServer', () => {
  it('takes the new value where nothing was typed and keeps an edit', () => {
    expect(followServer('a', 'a', 'b')).toBe('b')
    expect(followServer('typed', 'a', 'b')).toBe('typed')
    expect(followServer(' b ', 'a', 'b')).toBe('b')
    expect(followServer('', 'Acme', 'KloudChat')).toBe('KloudChat')
    expect(followServer('', 'a', 'a')).toBe('')
    expect(followServer(['chat'], ['chat'], ['chat', 'av'])).toEqual(['chat', 'av'])
  })
})
