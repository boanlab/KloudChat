import { describe, expect, it } from 'vitest'
import { superRouteLabel } from './superAgent'
import type { SuperAgentRoute } from '@/types'

const base: SuperAgentRoute = {
  mode: 'super_strict', taskClass: 'reasoning', source: 'rule', reasonCode: 'reasoning_markers',
  selectedModel: 'local/qwen3.8-27b', effort: 'high', pick: 'rule', tools: 'full',
  routerVersion: 'v',
}
const label = (id: string) => ({
  'local/qwen3.8-27b': 'Qwen3.8 27B',
  'local/qwen3.8-flash': 'Qwen3.8 Flash',
})[id] ?? id
const t = (s: string) => s

describe('superRouteLabel on the material row', () => {
  it('names the material row', () => {
    expect(superRouteLabel({ ...base, row: 'material' }, label, t).label).toBe(
      '이번 답변: Qwen3.8 27B · 복잡한 추론 · 내부 자료 분석에 적합한 모델 사용')
  })
  it('names the model that carried the turn on and the one that failed', () => {
    const route = { ...base, row: 'material' as const, fallbackModel: 'local/qwen3.8-flash',
      fallbackReason: 'timeout' as const }
    expect(superRouteLabel(route, label, t).label).toBe(
      '이번 답변: Qwen3.8 Flash · 복잡한 추론 · 내부 자료 분석에 적합한 모델 사용 · Qwen3.8 27B 모델이 응답하지 않아 다른 모델로 답변')
  })
  it('says when a model that failed lately was passed over', () => {
    const route = { ...base, selectedModel: 'local/qwen3.8-flash', pick: 'fallback',
      skipped: 'local/qwen3.8-27b' }
    expect(superRouteLabel(route, label, t).label).toContain('Qwen3.8 27B 모델이 최근 응답하지 않아 제외')
  })
})

describe('superRouteLabel on the complex document row', () => {
  const doc: SuperAgentRoute = {
    ...base, taskClass: 'document', source: 'document', reasonCode: 'document_surface', row: 'complex_document',
    complexReason: 'form', complexSignals: ['form'],
  }
  it('names the row and why the document counted as complex', () => {
    expect(superRouteLabel(doc, label, t).label).toBe('이번 답변: Qwen3.8 27B · 복잡한 문서 · 양식 적용됨')
    expect(superRouteLabel({ ...doc, complexReason: 'coverage' }, label, t).label).toContain('모든 자료 반영')
    expect(superRouteLabel({ ...doc, complexReason: 'tools' }, label, t).label).toContain('차트·이미지 작업')
    expect(superRouteLabel({ ...doc, complexReason: 'long_source' }, label, t).label).toContain('긴 자료')
  })
  it('says why another model wrote it', () => {
    const waited = { ...doc, fallbackModel: 'local/qwen3.8-flash', fallbackReason: 'queue' as const }
    expect(superRouteLabel(waited, label, t).label).toBe(
      '이번 답변: Qwen3.8 Flash · 복잡한 문서 · 양식 적용됨 · Qwen3.8 27B 모델의 대기가 길어 다른 모델로 답변')
  })
  it('a simple document reads as before', () => {
    expect(superRouteLabel({ ...doc, row: undefined, complexReason: undefined }, label, t).label).toBe(
      '이번 답변: Qwen3.8 27B · 보고서·슬라이드')
  })
})
