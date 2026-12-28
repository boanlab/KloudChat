import { describe, expect, it } from 'vitest'
import type { ModelInfo } from '@/types'
import { localOnlyView, selfHosted, sessionView } from './localOnly'

const row = (id: string, dataBoundary: ModelInfo['dataBoundary'], strictLocal: boolean) =>
  ({ id, label: id, dataBoundary, strictLocal } as ModelInfo)

describe('local-only view', () => {
  const twinned = row('local/flash', 'hybrid', false)
  const inside = row('local/27b', 'self_hosted', true)
  const outside = row('openrouter/x', 'external', false)

  it('makes a twinned local model strict, and leaves the row itself alone', () => {
    expect(localOnlyView(twinned)).toMatchObject({ dataBoundary: 'self_hosted', strictLocal: true })
    expect(twinned.strictLocal).toBe(false)
  })

  it('changes nothing else', () => {
    expect(localOnlyView(inside)).toBe(inside)
    expect(localOnlyView(outside)).toBe(outside)
  })

  it('follows the conversation', () => {
    expect(sessionView(twinned, { localOnly: true })?.strictLocal).toBe(true)
    expect(sessionView(twinned, { localOnly: false })).toBe(twinned)
    expect(sessionView(twinned, null)).toBe(twinned)
    expect(sessionView(undefined, { localOnly: true })).toBeUndefined()
  })

  it('counts every local model as self-hosted', () => {
    expect([twinned, inside, outside].map(selfHosted)).toEqual([true, true, false])
  })
})
