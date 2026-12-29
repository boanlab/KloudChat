/** Words for published bots: check findings, exclusions, audience, review, pause reason, visitor notice, badges. */

import { useEffect, useMemo } from 'react'
import { create } from 'zustand'
import { ApiError, BASE_URL, botsApi, publicationsApi } from '@/lib/api'
import type { BotChannel, BotListItem, BotLimits, BotPage as BotPageData, BotVisibility, Publication, PublicationSettings, PublicationStatus, ShowProcess } from '@/lib/api'
import { useStore } from '@/store/useStore'
import type { AgentPublication } from '@/types'
import type { Translator } from '@/lib/useT'

/** Why an agent cannot be published as it stands. */
export const PROBLEM_LABEL: Record<string, string> = {
  no_local_model: '사용할 수 있는 내부 모델이 없어 공유할 수 없습니다. 관리자에게 문의하세요.',
  not_chat: '대화로 답변하는 에이전트만 챗봇으로 공유할 수 있습니다.',
  sealed: '지침이 비공개인 사본은 공유할 수 없습니다.',
  own_process: '직접 구성한 진행 과정을 사용하는 에이전트는 챗봇으로 공유할 수 없습니다.',
  credits: '남은 크레딧이 없어 공유할 수 없습니다.',
  account: '계정이 활성 상태가 아니므로 공유할 수 없습니다.',
  retired: '더 이상 제공하지 않는 에이전트입니다.',
  not_owner: '내 에이전트만 공유할 수 있습니다.',
}

/** What a published bot does not use, whatever the agent has. */
export const DISABLED_LABEL: Record<string, string> = {
  memory: '내 메모리',
  personal: '개인 맞춤 설정',
  files: '내 다른 파일·프로젝트',
  connectors: 'MCP 서버',
  web: '웹 검색',
  documents: '문서·슬라이드 만들기',
  tools: '자료 찾기·계산을 제외한 도구',
  skills: '스킬',
  questions: '작성 전 질문',
  own_checks: '직접 만든 검사 스킬',
}

export const FINDING_LABEL: Record<string, string> = {
  phone: '휴대전화 번호',
  email: '개인 이메일',
  government_id: '주민등록번호',
  payment_card: '카드 번호',
  ip_address: 'IP 주소',
}

export const STATUS_LABEL: Record<PublicationStatus, string> = {
  draft: '준비 중',
  pending: '승인 대기',
  approved: '공유 중',
  paused: '일시 중지됨',
  rejected: '반려됨',
  revoked: '닫힘',
}

export const PAUSE_LABEL: Record<string, string> = {
  owner: '만든 사람이 일시 중지했습니다.',
  admin: '관리자가 일시 중지했습니다.',
  credits: '만든 사람의 크레딧이 소진되어 일시 중지되었습니다. 크레딧이 충전되면 다시 열립니다.',
  account: '만든 사람의 계정을 사용할 수 없어 일시 중지되었습니다.',
  model: '답변에 사용하는 내부 모델을 이용할 수 없어 일시 중지되었습니다. 새 버전으로 다시 공유하세요.',
}

export const SHOW_PROCESS_LABEL: Record<ShowProcess, string> = {
  none: '숨김',
  summary: '단계 이름만',
  full: '자세히',
}

export const RETENTION_DAYS = [7, 14, 30, 90, 180]

/** Who a bot is open to, narrowest first. */
export const VISIBILITIES: BotVisibility[] = ['internal', 'link', 'external']

export const VISIBILITY_LABEL: Record<BotVisibility, string> = {
  internal: '우리 조직',
  link: '링크를 아는 사람',
  external: '누구나',
}

export const VISIBILITY_HINT: Record<BotVisibility, string> = {
  internal: '구성원이 「공유된 에이전트」에서 찾아 사용할 수 있습니다. 승인 없이 바로 공유됩니다.',
  link: '링크가 있으면 로그인 없이 사용할 수 있습니다. 목록에는 표시되지 않습니다. 관리자 승인이 필요합니다.',
  external: '공개 목록과 검색에 표시됩니다. 관리자 승인이 필요합니다.',
}

/** Daily credit cap a share dialog starts with when the scope needs approval. */
export const DEFAULT_CREDITS_PER_DAY = 3000

export type ScopeState = 'open' | 'pending' | 'none'

/** One scope as the owner reads it: open now, asked of an administrator, or not asked. */
export function scopeState(
  pub: Pick<Publication, 'visibility' | 'requestedVisibility' | 'reviewState'>,
  scope: BotVisibility,
): ScopeState {
  const rank = (v: BotVisibility) => VISIBILITIES.indexOf(v)
  if (rank(scope) <= rank(pub.visibility)) return 'open'
  if (pub.reviewState === 'pending' && pub.requestedVisibility && rank(scope) <= rank(pub.requestedVisibility)) return 'pending'
  return 'none'
}

const SCOPE_SHORT: Record<BotVisibility, string> = { internal: '우리 조직', link: '링크', external: '누구나' }

/** The one badge a shared agent wears: where it is open and, when asked, where it waits. */
export function shareBadge(pub: AgentPublication, t: Translator): string {
  if (pub.status === 'paused') return t('일시 중지됨')
  const open = t(VISIBILITY_LABEL[pub.visibility])
  if (pub.reviewState === 'pending' && pub.requestedVisibility) {
    return `${open} · ${t('{scope} 승인 대기').replace('{scope}', t(SCOPE_SHORT[pub.requestedVisibility]))}`
  }
  return open
}

/** The owner's view of a request: what is waiting, or why it was refused. */
export function reviewLine(pub: Publication, t: Translator): string {
  const asked = pub.requestedVisibility ? t(VISIBILITY_LABEL[pub.requestedVisibility]) : ''
  if (pub.reviewState === 'pending') {
    if (asked && pub.pendingVersionId) return t('관리자가 공유 범위({scope})와 새 버전을 검토하고 있습니다.').replace('{scope}', asked)
    if (asked) return t('관리자가 공유 범위({scope})를 검토하고 있습니다. 승인되기 전에는 현재 범위로 운영됩니다.').replace('{scope}', asked)
    if (pub.requestedChannels && !pub.pendingVersionId) return t('관리자가 채널 요청을 검토하고 있습니다. 승인되기 전에는 지금 열린 채널만 사용할 수 있습니다.')
    return t('관리자가 새 버전을 검토하고 있습니다. 승인되기 전에는 기존 승인 버전이 답변합니다.')
  }
  if (pub.reviewState === 'rejected') {
    const what = asked ? t('{scope} 요청이 반려되었습니다.').replace('{scope}', asked) : t('새 버전이 반려되었습니다.')
    return pub.reviewNote ? `${what} ${t('사유: {reason}').replace('{reason}', pub.reviewNote)}` : what
  }
  return ''
}

/** Notice before the first question; asks consent with 「대화 열람」 on; accountless visitors learn it stays in this browser. */
export function noticeLines(view: 'off' | 'on', days: number, t: Translator, signedIn = true): string[] {
  const lines =
    view === 'on'
      ? [
          t('입력 내용은 이 챗봇을 만든 사람의 계정으로 처리되고 기록됩니다.'),
          t.n('이 챗봇을 만든 사람이 대화 내용을 볼 수 있습니다. 대화는 {n}일 뒤 삭제됩니다.', days),
        ]
      : [t('입력 내용은 이 챗봇을 만든 사람의 계정으로 처리되고 기록됩니다. 만든 사람에게는 챗봇 개선을 위해 개인정보를 가린 통계만 표시됩니다.')]
  lines.push(t('AI가 생성한 답변이며, 이용량에 따라 외부 AI 서비스를 통해 제공될 수 있습니다.'))
  if (!signedIn) {
    if (view !== 'on') lines.push(t.n('마지막 질문 후 {n}일이 지나면 대화가 삭제됩니다.', days))
    lines.push(t('로그인하지 않으면 이 브라우저에서만 대화를 이어갈 수 있습니다. 쿠키를 지우면 대화를 다시 열 수 없습니다.'))
  }
  lines.push(t('개인정보를 입력하지 마세요.'))
  return lines
}

/** The one line above the question box, in place of the whole notice; 「자세히」 opens `noticeLines`. */
export function consentLine(view: 'off' | 'on', days: number, t: Translator): string {
  return view === 'on'
    ? t.n('대화는 만든 사람의 계정으로 처리되며 만든 사람이 볼 수 있습니다. {n}일 뒤 삭제됩니다. 개인정보를 입력하지 마세요.', days)
    : t.n('대화는 만든 사람의 계정으로 처리되고 {n}일 뒤 삭제됩니다. 개인정보를 입력하지 마세요.', days)
}

/** On the owner's preview: why the address is not open to people outside yet; empty once it is. */
export function previewReason(
  bot: Pick<BotPageData, 'visibility' | 'requestedVisibility' | 'reviewState'>,
  t: Translator,
): string {
  if (bot.visibility !== 'internal') return ''
  const asked = bot.requestedVisibility ? t(VISIBILITY_LABEL[bot.requestedVisibility]) : ''
  if (asked && bot.reviewState === 'pending') {
    return t('「{scope}」 공유가 승인 대기 중입니다. 승인되기 전에는 우리 조직 구성원만 열 수 있습니다.').replace('{scope}', asked)
  }
  if (asked && bot.reviewState === 'rejected') {
    return t('「{scope}」 공유 요청이 반려되었습니다. 지금은 우리 조직 구성원만 열 수 있습니다.').replace('{scope}', asked)
  }
  return t('우리 조직 구성원만 로그인한 뒤 열 수 있습니다.')
}

/** A refused question, in words a visitor can act on. */
export function botErrorMessage(err: unknown, t: Translator, maxChars?: number): string {
  const code = err instanceof ApiError ? err.detail : ''
  const wait = err instanceof ApiError ? err.retryAfter : undefined
  switch (code) {
    case 'visitor_rate_limited':
      // The minute's limit says how long is left; a day's says tomorrow.
      return wait && wait <= 120
        ? t.n('질문을 너무 자주 보냈습니다. {n}초 뒤에 다시 시도하세요.', wait)
        : t('질문을 너무 자주 보냈습니다. 잠시 뒤 다시 시도하세요.')
    case 'visitor_daily_limit':
      return t('오늘 보낼 수 있는 질문을 모두 사용했습니다. 내일 다시 이용하세요.')
    case 'daily_credits_reached':
      return t('이 챗봇의 오늘 크레딧 한도에 도달했습니다. 내일 다시 이용하세요.')
    case 'visitor_cookie_required':
      return t('브라우저가 쿠키를 차단하고 있어 대화를 시작할 수 없습니다. 쿠키를 허용한 뒤 다시 여세요.')
    case 'bot_rate_limited':
    case 'bot_busy':
      return t('지금 이 챗봇의 이용량이 많습니다. 잠시 뒤 다시 시도하세요.')
    case 'daily_turns_reached':
    case 'daily_tokens_reached':
      return t('이 챗봇의 오늘 이용 한도에 도달했습니다. 내일 다시 이용하세요.')
    case 'conversation_full':
      return t('대화가 너무 길어졌습니다. 새 대화를 시작하세요.')
    case 'too_long':
      return t('질문이 너무 깁니다. {n}자 이내로 줄이세요.').replace('{n}', String(maxChars ?? ''))
    case 'bot_paused':
      return t('지금은 이 챗봇을 사용할 수 없습니다.')
    case 'consent_required':
      return t('이용 안내를 다시 확인하세요.')
    case 'published_model_unavailable':
      return t('지금은 답변할 수 없습니다. 잠시 뒤 다시 시도하세요.')
    case 'visitor_blocked':
      return t('이 챗봇을 사용할 수 없습니다.')
    default:
      return t('답변을 받지 못했습니다. 다시 시도하세요.')
  }
}

/** The bot's address, for copying. */
export function botUrl(slug: string): string {
  return `${window.location.origin}/b/${slug}`
}

/* ── channels ─────────────────────────────────────────────────────────── */

/** Where a bot reaches beyond its own page, each opened by an administrator. */
export const CHANNELS: BotChannel[] = ['embed', 'api', 'mcp']

export const CHANNEL_LABEL: Record<BotChannel, string> = {
  embed: '다른 사이트에 삽입',
  api: 'API',
  mcp: 'MCP',
}

export const CHANNEL_HINT: Record<BotChannel, string> = {
  embed: '내 사이트에 대화창을 삽입합니다. 공유 범위가 「누구나」일 때 사용할 수 있습니다.',
  api: '내 프로그램에서 OpenAI 호환 API로 호출합니다. 공유 범위가 「링크를 아는 사람」 또는 「누구나」일 때 사용할 수 있습니다.',
  mcp: 'AI 앱에 이 챗봇을 도구로 연결합니다. 공유 범위가 「링크를 아는 사람」 또는 「누구나」일 때 사용할 수 있습니다.',
}

export const CHANNEL_ERROR: Record<string, string> = {
  bad_origin: 'https://로 시작하는 사이트 주소를 경로 없이 입력하세요.',
  origins_required: '삽입할 사이트 주소를 하나 이상 입력하세요.',
  channel_needs_audience: '현재 공유 범위에서는 이 채널을 사용할 수 없습니다. 먼저 공유 범위를 넓히세요.',
  credits_cap_required: '채널을 열려면 하루 최대 크레딧을 설정하세요.',
  revoked: '닫힌 챗봇입니다.',
}

/** Framing needs everyone; API and MCP an audience beyond members. */
export function channelAllowed(visibility: BotVisibility, channel: BotChannel): boolean {
  if (channel === 'embed') return visibility === 'external'
  return visibility !== 'internal'
}

export type ChannelState = 'open' | 'pending' | 'closed'

/** One channel as the owner reads it. */
export function channelState(pub: Publication, channel: BotChannel): ChannelState {
  if (pub.channels?.[channel]) return 'open'
  if (pub.reviewState === 'pending' && pub.requestedChannels?.[channel]) return 'pending'
  return 'closed'
}

/** The API's address as other programs reach it. */
export function apiBase(): string {
  return new URL(BASE_URL, window.location.origin).href.replace(/\/$/, '')
}

export function mcpUrl(slug: string): string {
  return `${apiBase()}/bots/mcp/${slug}`
}

/** The line a site pastes to frame the bot. */
export function embedSnippet(slug: string): string {
  return `<script src="${window.location.origin}/embed/widget.js" data-bot="${slug}" async></script>`
}

/** The owner's refusals on the audience, in words. */
export const SCOPE_ERROR: Record<string, string> = {
  credits_cap_required: '조직 밖으로 공유하려면 하루 최대 크레딧을 설정하세요.',
  revoked: '닫힌 챗봇입니다.',
  no_change: '이전 버전에서 변경된 내용이 없어 새 버전을 만들지 않았습니다.',
}

interface BotAttention {
  /** The caller's bots with something new to look at. */
  bots: number
  /** For an administrator: requests waiting for review. */
  reviews: number
  refresh: () => Promise<void>
}

export const useBotAttention = create<BotAttention>((set) => ({
  bots: 0,
  reviews: 0,
  refresh: async () => {
    try {
      set(await publicationsApi.attention())
    } catch {
      /* the badge is a convenience; a failed read leaves it as it was */
    }
  },
}))

/** Where members find agents others shared or published to them; `/bots` lands here. */
export const SHARED_AGENTS_PATH = '/customize?tab=agents&view=explore'

interface SharedBots {
  rows: BotListItem[]
  /** The account the rows were read for. */
  loadedFor: string | null
  /** The account whose first read has answered (or failed). */
  readFor: string | null
  load: (userId: string) => Promise<void>
}

/** Bots listed to members, read once per account; the hub and the composer show them as agents. */
const useSharedBots = create<SharedBots>((set, get) => ({
  rows: [],
  loadedFor: null,
  readFor: null,
  load: async (userId) => {
    if (get().loadedFor !== userId) set({ loadedFor: userId, rows: [] })
    try {
      set({ rows: await botsApi.list() })
    } catch {
      /* the list is an addition; a failed read leaves it as it was */
    } finally {
      if (get().loadedFor === userId) set({ readFor: userId })
    }
  },
}))

/** Others' approved bots. One also shared as an agent is listed as the bot, which has its files. */
function memberBots(rows: BotListItem[]): BotListItem[] {
  return rows.filter((b) => !b.mine && b.status === 'approved')
}

/** Loads the member bot list when first needed; `memberBots` of it. */
export function useMemberBots(): BotListItem[] {
  const loadedFor = useSharedBots((s) => s.loadedFor)
  const load = useSharedBots((s) => s.load)
  const userId = useStore((s) => s.user?.id)
  useEffect(() => {
    if (userId && loadedFor !== userId) void load(userId)
  }, [userId, loadedFor, load])
  return useHeldMemberBots()
}

/** The member bots already read, asking for nothing. */
export function useHeldMemberBots(): BotListItem[] {
  const rows = useSharedBots((s) => s.rows)
  const loadedFor = useSharedBots((s) => s.loadedFor)
  const userId = useStore((s) => s.user?.id)
  const ready = !!userId && loadedFor === userId
  return useMemo(() => (ready ? memberBots(rows) : []), [ready, rows])
}

/** The member bot list has not answered yet for this account (a list showing it waits, not reflows). */
export function useMemberBotsPending(): boolean {
  const readFor = useSharedBots((s) => s.readFor)
  const userId = useStore((s) => s.user?.id)
  return !!userId && readFor !== userId
}

/** Copies a bot as the caller's own agent; resolves to the copy's id. */
export async function copyBot(slug: string): Promise<string> {
  const row = await botsApi.copy(slug)
  const userId = useStore.getState().user?.id
  await Promise.all([useStore.getState().loadWorkspace(), userId ? useSharedBots.getState().load(userId) : null])
  return row.id
}

/** Reads the bot badges on sign-in and every few minutes after. Mounted once, in the shell. */
export function useBotAttentionBadge() {
  const refresh = useBotAttention((s) => s.refresh)
  const userId = useStore((s) => s.user?.id)
  useEffect(() => {
    if (!userId) return
    void refresh()
    const timer = setInterval(() => void refresh(), 5 * 60_000)
    return () => clearInterval(timer)
  }, [userId, refresh])
}

/** The settings a bot's owner chooses, in the publish dialog and on the dashboard. */
export interface SettingsDraft {
  title: string
  description: string
  greeting: string
  prompts: string
  placeholder: string
  showProcess: ShowProcess
  showSources: boolean
  allowCopy: boolean
  retentionDays: number
  conversationView: 'off' | 'on'
  limits: BotLimits
}

/** The largest daily credit cap the server stores (`publishing.CREDITS_PER_DAY_MAX`). */
export const CREDITS_PER_DAY_MAX = 100_000_000

/** A daily credit cap as typed: a whole number from 1 up to the largest, or undefined. */
export function creditsCap(raw: string | number | undefined): number | undefined {
  if (typeof raw === 'string' && !/^\s*\d+\s*$/.test(raw)) return undefined
  const value = Number(raw)
  return Number.isInteger(value) && value >= 1 && value <= CREDITS_PER_DAY_MAX ? value : undefined
}

export function toSettings(draft: SettingsDraft): PublicationSettings {
  return {
    title: draft.title.trim() || undefined,
    description: draft.description.trim(),
    branding: {
      greeting: draft.greeting.trim(),
      suggestedPrompts: draft.prompts.split('\n').map((p) => p.trim()).filter(Boolean).slice(0, 4),
      placeholder: draft.placeholder.trim(),
    },
    showProcess: draft.showProcess,
    showSources: draft.showSources,
    allowCopy: draft.allowCopy,
    retentionDays: draft.retentionDays,
    conversationView: draft.conversationView,
    limits: draft.limits,
  }
}
