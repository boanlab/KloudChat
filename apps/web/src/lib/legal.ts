import { formatDate } from './utils'

/** Published documents; order as on screen, mirrors `services/legal.py`. */
export type LegalKind = 'privacy' | 'terms' | 'collection' | 'ai'

/** Korean source labels, translated where shown. */
export const LEGAL_LABEL: Record<LegalKind, string> = {
  privacy: '개인정보 처리방침',
  terms: '이용약관',
  collection: '개인정보 수집·이용 안내',
  ai: 'AI 이용 안내',
}

export type LegalState = 'current' | 'scheduled' | 'past' | 'withdrawn'

export const LEGAL_STATE: Record<LegalState, string> = {
  current: '시행 중',
  scheduled: '시행 예정',
  past: '이전 버전',
  withdrawn: '게시 중지됨',
}

/** `/auth/config`'s list: what is published, and whether sign-up must agree to it. */
export interface LegalLink {
  kind: LegalKind
  version: number
  agree: boolean
}

/** A document this account must agree to before the app opens; `revised`: it agreed to an earlier version. */
export interface AgreementDue {
  kind: LegalKind
  version: number
  revised: boolean
}

export interface LegalVersion {
  version: number
  effectiveOn: string | null
  publishedAt: string
  state: LegalState
}

export interface LegalDocument extends LegalVersion {
  kind: LegalKind
  bodyKo: string
  bodyEn: string
  versions: LegalVersion[]
}

export interface LegalText {
  bodyKo: string
  bodyEn: string
  effectiveOn: string | null
}

export interface LegalEditor extends LegalText {
  kind: LegalKind
  agree: boolean
  /** Where the text in the editor comes from. */
  source: 'draft' | 'published' | 'starter'
  draftSavedAt: string | null
  versions: (LegalVersion & { askAgain: boolean; bodyKo: string; bodyEn: string })[]
}

/** Placeholders left to fill in (「【기관명】」), each once; mirrors `legal.blanks`. */
export const blanksIn = (text: string) => [...new Set(text.match(/【[^【】\n]{1,60}】/g) ?? [])]

/** A calendar day, the same in every time zone. */
export const formatDay = (day: string | null) => (day ? formatDate(`${day}T12:00:00Z`) : '—')

/** Kind → version ticked; a newer version is asked again. */
export type Agreed = Partial<Record<LegalKind, number>>

export const missesAgreement = (items: Pick<LegalLink, 'kind' | 'version'>[], agreed: Agreed) =>
  items.some((d) => agreed[d.kind] !== d.version)
