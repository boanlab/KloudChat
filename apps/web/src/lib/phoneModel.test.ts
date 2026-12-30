import { describe, expect, it } from 'vitest'
import { phoneModelParts } from './phoneModel'

const t = (s: string) => s
const m = (name: string, dataBoundary: string, strictLocal = false) =>
  ({ name, label: name, dataBoundary, strictLocal }) as Parameters<typeof phoneModelParts>[0]

describe('phoneModelParts', () => {
  it('shows the whole name, without a trailing parenthesis, and where it runs', () => {
    expect(phoneModelParts(m('Qwen3.8 27B', 'self_hosted'), t)).toEqual({ core: 'Qwen3.8 27B', place: '내부' })
    expect(phoneModelParts(m('Z Image Turbo (Local)', 'self_hosted', true), t)).toEqual({ core: 'Z Image Turbo', place: '내부 전용' })
  })
})
