import type { ModelInfo, PrivacyRouting, SearchConsent } from '@/types'

/** Interface labels for the privacy detector's categories, shared by the composer dialog and the transcript. */
export const FINDING_LABEL: Record<string, string> = {
  email: '이메일',
  phone: '전화번호',
  government_id: '주민 식별번호',
  payment_card: '결제카드',
  ip_address: 'IP 주소',
  api_key: 'API 키',
  jwt: 'JWT',
  private_key: '개인키',
}

const CONTEXT_SOURCES = new Set([
  'conversation_history', 'attachments', 'user_instructions', 'project_instructions',
  'project_design', 'project_knowledge', 'memory', 'agent', 'skills', 'tool_definitions',
])

function requestMaskingLabel(findings: PrivacyRouting['findingCounts']): string {
  const sources = (findings ?? []).filter((finding) =>
    finding.count > 0 && !['tool_output', 'assistant_output'].includes(finding.source),
  ).map((finding) => finding.source)
  if (!sources.length || sources.some((source) => source !== 'current_input' && !CONTEXT_SOURCES.has(source))) {
    return '개인정보를 가려 전송함'
  }
  const input = sources.includes('current_input')
  const context = sources.some((source) => CONTEXT_SOURCES.has(source))
  return input && context ? '요청·참고자료의 개인정보를 가려 전송함'
    : input ? '입력 내용의 개인정보를 가려 전송함' : '참고자료의 개인정보를 가려 전송함'
}

/** Only aggregate labels reach the tooltip, never original values or unknown metadata strings. */
export function maskingCategories(findings: PrivacyRouting['findingCounts']) {
  const counts = new Map<string, number>()
  for (const finding of findings ?? []) {
    if (!Number.isSafeInteger(finding.count) || finding.count <= 0) continue
    const label = Object.hasOwn(FINDING_LABEL, finding.category)
      ? FINDING_LABEL[finding.category] : '기타 민감정보'
    counts.set(label, (counts.get(label) ?? 0) + finding.count)
  }
  return [...counts].map(([label, count]) => ({ label, count }))
}

/** A message's search-consent record (`routing.searchConsent`), when it has one. */
export function searchCardOf(message: { routing?: unknown }): SearchConsent | undefined {
  const routing = message.routing
  if (!routing || typeof routing !== 'object' || !('searchConsent' in routing)) return undefined
  const found = (routing as { searchConsent?: SearchConsent }).searchConsent
  return found && typeof found === 'object' ? found : undefined
}

const STRICT_ACTIONS = new Set(['strict_local', 'route_strict_local', 'internal_strict_local'])

/** The turn ran on strict-local models only: nothing was masked, nothing left. */
export function isStrictAction(action: string | null | undefined): boolean {
  return !!action && STRICT_ACTIONS.has(action)
}

/** The boundary an answer's badge shows: the turn's own record first, the catalogue row only without one.
 *  An answer an outside fallback gave shows that model's boundary; a turn kept inside (strict action,
 *  local-only conversation) cannot hand over to the outside twin, so `hybrid` reads as self-hosted there. */
export function answerBoundary(
  model: Pick<ModelInfo, 'dataBoundary'> | undefined,
  routing: Pick<PrivacyRouting, 'dataBoundary' | 'action' | 'fallback'> | null | undefined,
  session: { localOnly?: boolean } | null | undefined,
): ModelInfo['dataBoundary'] | undefined {
  if (routing?.fallback?.external) return routing.fallback.dataBoundary ?? 'external'
  const recorded = routing?.dataBoundary && routing.dataBoundary !== 'mixed' ? routing.dataBoundary : undefined
  const boundary = recorded ?? model?.dataBoundary
  if (boundary !== 'hybrid') return boundary
  return isStrictAction(routing?.action) || session?.localOnly ? 'self_hosted' : boundary
}

/** Request-protection badge from the routing record (`base`: how protected; `search`: strict-local web handling, `n` searches); untranslated, null when nothing is claimed. */
export function requestProtection(routing: Partial<PrivacyRouting> | null | undefined): {
  base: string
  search: string | null
  n: number
  tone: 'success' | 'warn'
} | null {
  if (!routing) return null
  const consent = routing.searchConsent
  const requested = routing.initialAction ?? routing.action
  const search = consent ? searchConsentLabel(consent) : null
  const n = consent ? searchCount(consent) : 0
  // A search-consent record exists only on strict-local turns.
  if ((requested && STRICT_ACTIONS.has(requested)) || consent) {
    return { base: '내부 모델로만 처리됨', search, n, tone: 'success' }
  }
  if (requested === 'mask_external') {
    return { base: requestMaskingLabel(routing.findingCounts), search: null, n: 0, tone: 'success' }
  }
  if (requested === 'send_raw_external') {
    // Raw request sent; tool output may have been masked afterwards.
    return {
      base: routing.action === 'send_raw_external' ? '확인 후 원문 외부 전송' : '확인 후 요청 원문 외부 전송',
      search: null,
      n: 0,
      tone: 'warn',
    }
  }
  return null
}

/** Searches a strict-local turn actually sent. */
function searchCount(consent: SearchConsent): number {
  if (consent.status !== 'allowed' && consent.status !== 'auto') return 0
  return consent.searches ?? consent.queries.length
}

/** What the turn did about the web, untranslated (`{n}` filled by the caller). */
export function searchConsentLabel(consent: SearchConsent): string {
  if (consent.status === 'pending') return '외부 검색 확인 대기'
  return searchCount(consent) > 0 ? '외부 검색 {n}회(허용)' : '외부 검색 안 함'
}
