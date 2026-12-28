import { describe, expect, it } from 'vitest'
import { answerBoundary, requestProtection, searchConsentLabel } from './privacy'
import type { PrivacyRouting, SearchConsent } from '@/types'

const base: PrivacyRouting = {
  requestedModels: ['local/writer'], routedModels: ['local/writer'],
  effectiveModels: ['local/writer'], actualModels: [], action: 'none', dataBoundary: 'self_hosted',
}
const consent = (status: SearchConsent['status'], queries: string[] = [], searches?: number): SearchConsent =>
  ({ status, queries, ...(searches !== undefined ? { searches } : {}) })

describe('request protection badge', () => {
  it('says strict-local for every strict-local action, the internal-data move included', () => {
    for (const action of ['strict_local', 'route_strict_local', 'internal_strict_local'] as const) {
      expect(requestProtection({ ...base, action })?.base).toBe('내부 모델로만 처리됨')
    }
    // Masking tool output afterwards keeps the turn strict-local
    expect(requestProtection({ ...base, initialAction: 'internal_strict_local', action: 'strict_local' })?.base)
      .toBe('내부 모델로만 처리됨')
  })

  it('never claims the request went out unless it did', () => {
    expect(requestProtection({ ...base, action: 'none' })).toBeNull()
    expect(requestProtection({ ...base, action: 'send_raw_external' })?.base).toBe('확인 후 원문 외부 전송')
    expect(requestProtection({ ...base, initialAction: 'send_raw_external', action: 'mask_external' })?.base)
      .toBe('확인 후 요청 원문 외부 전송')
    expect(requestProtection({ ...base, action: 'mask_external' })?.base).toBe('개인정보를 가려 전송함')
  })

  it('adds what the strict-local turn did about the web', () => {
    const allowed = requestProtection({ ...base, action: 'internal_strict_local',
      searchConsent: consent('allowed', ['연합학습 BN'], 1) })
    expect([allowed?.base, allowed?.search, allowed?.n]).toEqual(['내부 모델로만 처리됨', '외부 검색 {n}회(허용)', 1])
    for (const status of ['declined', 'blocked', 'unavailable', 'none'] as const) {
      expect(searchConsentLabel(consent(status))).toBe('외부 검색 안 함')
    }
    expect(searchConsentLabel(consent('pending', ['q']))).toBe('외부 검색 확인 대기')
    // allowed but nothing ran: not counted as a search
    expect(searchConsentLabel(consent('allowed', [], 0))).toBe('외부 검색 안 함')
    // a document's routing may carry only the search record
    expect(requestProtection({ searchConsent: consent('auto', ['a', 'b'], 2) })?.base).toBe('내부 모델로만 처리됨')
  })
})

describe('answer boundary badge', () => {
  const hybrid = { dataBoundary: 'hybrid' as const }
  it('reads a turn kept inside as self-hosted even when its model has an outside twin', () => {
    expect(answerBoundary(hybrid, { ...base, dataBoundary: 'hybrid', action: 'internal_strict_local' }, null))
      .toBe('self_hosted')
    expect(answerBoundary(hybrid, { ...base, dataBoundary: 'hybrid' }, { localOnly: true })).toBe('self_hosted')
    expect(answerBoundary(hybrid, null, { localOnly: true })).toBe('self_hosted')
  })

  it('prefers the turn record to the catalogue row', () => {
    expect(answerBoundary(hybrid, { ...base, dataBoundary: 'self_hosted' }, null)).toBe('self_hosted')
    expect(answerBoundary(hybrid, { ...base, dataBoundary: 'mixed' }, null)).toBe('hybrid')
    expect(answerBoundary(hybrid, null, null)).toBe('hybrid')
  })

  it('shows the outside twin that answered', () => {
    const fallback = { requestedModel: 'local/a', requestedBoundary: 'hybrid' as const, servedBy: 'openrouter/a',
      dataBoundary: 'external' as const, external: true, attempts: 1 }
    expect(answerBoundary(hybrid, { ...base, dataBoundary: 'hybrid', fallback }, null)).toBe('external')
  })
})
