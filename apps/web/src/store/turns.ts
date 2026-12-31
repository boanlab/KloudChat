/** A chat turn read from its stream. */
import {
  ApiError,
  PrivacyDecisionError,
  StreamStalledError,
  UnauthorizedError,
  errorCode,
  errorMessage,
  streamSession,
} from '@/lib/api'
import type { FormKind, FormRole, WebSearchSetting } from '@/lib/api'
import { refusalSentence, refusedBeforeWrite, streamFailureSentence, withRetryWait } from '@/lib/failures'
import { isStrictAction } from '@/lib/privacy'
import { counters } from '@/lib/usage'
import { uid } from '@/lib/utils'
import type { Message, PendingPlan, PrivacyAction, PrivacyRouting, SearchConsentAnswer } from '@/types'
import { adoptServerId, earlierAnswers, endRun, openTarget, showMade } from '@/store/conversations'
import { watchForDetachedAnswer } from '@/store/detachedTurns'
import { turnReasoning } from '@/store/models'
import { renewSession } from '@/store/signIn'
import { tr } from '@/store/state'
import type { StoreGet, StoreSet } from '@/store/state'
import { appliedSkillsStep, runStarted, settleRun, toStep, upsertStep, withStage } from '@/store/steps'

/** A failed HTTP response is not proof that the server stored nothing. */
export class ChatSendRecoveryError extends Error {
  readonly recovery: 'stored' | 'unknown'

  constructor(recovery: 'stored' | 'unknown') {
    super(`chat_send_${recovery}`)
    this.name = 'ChatSendRecoveryError'
    this.recovery = recovery
  }
}

/** Shown when a stream ends with neither `usage` nor `error`. */
export const CUT_OFF = '연결이 끊겨 답변이 중단되었습니다. 다시 시도하세요.'

/** A report or deck whose response dropped while the server still writes it. */
export const STILL_WRITING = '연결이 끊겼지만 작성은 계속되고 있습니다. 완료되면 여기에 표시됩니다.'

/** Why the turn failed, in a sentence somebody can act on. */
function turnFailure(err: unknown): string {
  if (err instanceof StreamStalledError) {
    return '모델이 응답하지 않아 요청을 중단했습니다. 다른 모델로 다시 생성하세요.'
  }
  // Already translated by lib/failures.ts.
  const named =
    err instanceof ApiError && err.status < 500 ? refusalSentence(errorCode(err), tr) : undefined
  if (named) return named
  // A 500 is our server failing, not the model; 502–504 is a gateway in front of the turn.
  if (err instanceof ApiError && err.status === 500) {
    return '서버 오류로 요청을 처리하지 못했습니다. 잠시 뒤 다시 시도하세요.'
  }
  if (err instanceof ApiError && err.status > 500) {
    return '모델 서버가 응답하지 않습니다. 잠시 뒤 다시 시도하세요.'
  }
  return '응답을 받지 못했습니다. 잠시 뒤 다시 시도하세요.'
}

export async function streamTurn(
  set: StoreSet,
  get: StoreGet,
  sessionId: string,
  text: string,
  model: string,
  opts: {
    /** Turn-only model override. */
    model?: string
    webSearch?: WebSearchSetting
    attachments?: string[]
    attachmentNames?: string[]
    attachmentRoles?: Record<string, FormRole>
    savedFormsOff?: FormKind[]
    activatedSkillIds?: string[]
    privacyAction?: PrivacyAction
    privacyDecisionToken?: string
    privacyModelId?: string
    retryOf?: string
    /** Answers to the agent's question card; `{}` goes on with what was given. */
    answers?: Record<string, string>
    searchConsent?: SearchConsentAnswer
    onAccepted?: () => void
  } = {},
) {
  let assistantId = uid('m')
  // Any reply answers the question card; the server clears it with this turn.
  if (get().sessions.find((c) => c.id === sessionId)?.pending?.stage === 'clarify') {
    setPending(set, sessionId, () => null)
  }
  const controller = new AbortController()
  const superseded = opts.retryOf ? earlierAnswers.get(opts.retryOf) : undefined
  if (opts.retryOf) earlierAnswers.delete(opts.retryOf)

  set((s) => ({
    running: { ...s.running, [sessionId]: () => controller.abort() },
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? {
            ...c,
            messages: [
              ...c.messages,
              {
                id: assistantId,
                role: 'assistant',
                content: '',
                model,
                createdAt: new Date().toISOString(),
                steps: [],
                superseded,
              } as Message,
            ],
          }
        : c,
    ),
  }))

  const patch = (fn: (m: Message) => Message) =>
    set((s) => ({
      sessions: s.sessions.map((c) =>
        c.id === sessionId
          ? { ...c, messages: c.messages.map((m) => (m.id === assistantId ? fn(m) : m)) }
          : c,
      ),
    }))

  // With streaming off, text is buffered and shown in one piece; steps stay live.
  const live = get().user?.preferences.streamResponses !== false
  let buffered = ''
  // Deltas joined and painted once per frame, so a long answer is not re-parsed per token.
  let pendingDelta = ''
  let flushHandle: ReturnType<typeof setTimeout> | number | null = null
  const paintSoon = (fn: () => void) =>
    typeof requestAnimationFrame === 'function' ? requestAnimationFrame(fn) : setTimeout(fn, 16)
  const flushDeltas = () => {
    if (flushHandle !== null) {
      if (typeof cancelAnimationFrame === 'function' && typeof flushHandle === 'number') {
        cancelAnimationFrame(flushHandle)
      } else {
        clearTimeout(flushHandle)
      }
      flushHandle = null
    }
    if (!pendingDelta) return
    const chunk = pendingDelta
    pendingDelta = ''
    patch((m) => ({ ...m, content: m.content + chunk }))
  }
  const queueDelta = (text: string) => {
    pendingDelta += text
    if (flushHandle === null) flushHandle = paintSoon(flushDeltas)
  }

  // Whether the turn ended with `usage`/`error`. See CUT_OFF.
  let settled = false
  let artifactAnnounced = false
  let accepted = false
  let followDetachedTurn = false

  try {
    for await (const event of streamSession(
      sessionId,
      {
        content: text,
        model: opts.model,
        webSearch: opts.webSearch,
        attachments: opts.attachments,
        attachmentRoles: opts.attachmentRoles,
        savedFormsOff: opts.savedFormsOff,
        activatedSkillIds: opts.activatedSkillIds,
        privacyAction: opts.privacyAction,
        privacyDecisionToken: opts.privacyDecisionToken,
        privacyModelId: opts.privacyModelId,
        retryOf: opts.retryOf,
        answers: opts.answers,
        openArtifact: openTarget(get),
        searchConsent: opts.searchConsent,
        reasoning: turnReasoning(get, sessionId),
      },
      controller.signal,
    )) {
      if (!accepted) {
        accepted = true
        opts.onAccepted?.()
      }
      // Anything that is not more text lands after the text already received.
      if (event.type !== 'delta') flushDeltas()
      switch (event.type) {
        case 'freshness_abstention': {
          const { type: _type, ...routing } = event
          patch((m) => ({ ...m, model: null, routing }))
          break
        }
        case 'tool_result_answer': {
          const { type: _type, ...origin } = event
          patch((m) => {
            // Keep privacy decisions, not the previously selected model.
            const previous = m.routing && 'action' in m.routing ? m.routing : undefined
            return { ...m, model: null, routing: { ...previous, ...origin } }
          })
          break
        }
        case 'privacy_route':
          if ('findingCounts' in event && event.findingCounts?.length) {
            const { type: _type, ...routing } = event
            markPrompt(set, sessionId, routing)
          }
          patch((m) => ({
            ...m,
            model:
              'actualModel' in event && event.actualModel
                ? event.actualModel
                : 'effectiveModels' in event
                  ? event.effectiveModels[0]
                  : m.model,
            routing:
              'effectiveModels' in event
                ? event
                : 'source' in event
                  ? m.routing && 'action' in m.routing
                    ? {
                        ...m.routing,
                        initialAction: m.routing.initialAction ?? m.routing.action,
                        action: event.action,
                        toolOutputMasked: event.count,
                      }
                    : m.routing
                  : event.lengthCheck
                    ? // No privacy routing on this turn: the measured lengths still go under the
                      // answer now, as they will after a reload.
                      ({ ...(m.routing ?? {}), lengthCheck: event.lengthCheck } as PrivacyRouting)
                    : m.routing,
          }))
          break
        case 'delta':
          if (live) queueDelta(event.text)
          else buffered += event.text
          break
        case 'retract':
          if (live) patch((m) => ({ ...m, content: m.content.replace(event.text, '') }))
          else buffered = buffered.replace(event.text, '')
          break
        case 'skills_applied':
          patch((m) => ({ ...m, steps: upsertStep(m.steps, appliedSkillsStep(event)) }))
          break
        case 'artifact':
          artifactAnnounced = true
          // Fetch the full document (cards have empty bodies); open the panel only when the model set out to make it.
          void Promise.all([get().loadArtifacts(), get().refreshArtifact(event.artifactId)]).then(
            () => {
              if (event.deliberate !== false) showMade(set, sessionId, event.artifactId)
            },
          )
          break
        case 'run':
          patch((m) => runStarted(m, event))
          break
        case 'step':
          if (event.stage) {
            const stage = event.stage
            patch((m) => withStage(m, stage))
            break
          }
          if (event.artifactId && event.status === 'done') {
            // an HWP tool saved a version mid-turn: the editor beside the chat shows it now
            const artifactId = event.artifactId
            void get().refreshArtifact(artifactId).then(() => showMade(set, sessionId, artifactId))
          }
          patch((m) => {
            const step = toStep(event as unknown as Record<string, unknown>)
            const steps = m.steps ?? []
            const at = steps.findIndex((s) => s.id === step.id)
            return {
              ...m,
              steps: at >= 0 ? steps.map((s, i) => (i === at ? step : s)) : [...steps, step],
            }
          })
          break
        case 'usage':
          settled = true
          patch((m) => ({
            ...m,
            // Planner's and reviewers' counters too; the line under the answer adds them up.
            usage: {
              ...counters(event),
              inputTokens: event.inputTokens,
              outputTokens: event.outputTokens,
              credits: event.credits,
            },
          }))
          if (event.credits) chargeCredits(set, event.credits)
          break
        case 'title':
          set((s) => ({
            sessions: s.sessions.map((c) =>
              c.id === sessionId ? { ...c, title: event.title } : c,
            ),
          }))
          break
        case 'error':
          settled = true
          patch((m) => {
            const kept = isStrictAction(m.routing && 'action' in m.routing ? m.routing.action : undefined) ||
              !!get().sessions.find((c) => c.id === sessionId)?.localOnly
            return { ...m, error: streamFailureSentence(event, tr, { keptInside: kept }) }
          })
          break
        // The agent stopped to ask before answering; its card holds the questions.
        case 'needs':
          settled = true
          setPending(set, sessionId, (p) => ({
            stage: 'clarify',
            request: text,
            attachments: opts.attachments ?? p?.attachments ?? [],
            answers: p?.answers ?? {},
            questions: event.questions,
          }))
          break
        case 'done':
          if (event.messageId) {
            adoptServerId(set, sessionId, assistantId, event.messageId)
            assistantId = event.messageId
          }
          break
        case 'search_consent':
          settled = true
          patch((m) => ({ ...m, content: event.content, routing: event.routing }))
          adoptServerId(set, sessionId, assistantId, event.messageId)
          assistantId = event.messageId
          break
      }
    }
  } catch (err) {
    if (err instanceof PrivacyDecisionError) {
      settled = true
      set((s) => ({
        sessions: s.sessions.map((c) =>
          c.id === sessionId
            ? { ...c, messages: c.messages.filter((m) => m.id !== assistantId) }
            : c,
        ),
      }))
      throw err
    } else if (err instanceof DOMException && err.name === 'AbortError') {
      settled = true
      patch((m) => ({ ...m, failure: 'stopped' }))
    } else if (refusedBeforeWrite(err)) {
      settled = true
      let sentence =
        refusalSentence(errorCode(err), tr) ??
        errorMessage(err, tr('요청을 처리하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
      if (err instanceof UnauthorizedError) {
        // The access token lapsed under the send; the refresh cookie usually renews it.
        const renewed = await renewSession(set, get)
        sentence = renewed
          ? tr('로그인이 갱신되었습니다. 메시지를 다시 보내세요.')
          : get().authenticated
            ? tr('로그인을 갱신하지 못했습니다. 연결을 확인한 뒤 메시지를 다시 보내세요.')
            : tr('로그인이 만료되었습니다. 다시 로그인한 뒤 메시지를 보내세요.')
      } else {
        sentence = withRetryWait(sentence, err, tr)
      }
      patch((m) => ({ ...m, error: sentence }))
      // Rethrown so the composer restores its draft.
      throw err
    } else {
      settled = true
      patch((m) => ({ ...m, error: withRetryWait(tr(turnFailure(err)), err, tr) }))
      // The server survives a dropped response; its answer may still land.
      followDetachedTurn = accepted
      // A stall is swallowed: the failed turn carries its own retry.
      if (err instanceof StreamStalledError) return
      throw err
    }
  } finally {
    flushDeltas()
    if (!live && buffered) patch((m) => ({ ...m, content: buffered }))
    patch(settleRun)
    if (!settled) {
      patch((m) => ({ ...m, error: tr(CUT_OFF) }))
      followDetachedTurn = accepted
    }
    else if (!artifactAnnounced) {
      // Usage can settle an empty completion; the server marks its question unanswered.
      patch((m) => !m.content && !m.error && !m.failure ? { ...m, failure: 'no_answer' } : m)
    }
    endRun(set, sessionId)
    if (followDetachedTurn) void watchForDetachedAnswer(set, get, sessionId)
    void get().loadSessions()
  }
}

/** Puts the waiting generation on the session, or takes it off. */
export function setPending(
  set: StoreSet,
  sessionId: string,
  next: (current: PendingPlan | null) => PendingPlan | null,
) {
  set((s) => ({
    sessions: s.sessions.map((c) =>
      c.id === sessionId ? { ...c, pending: next(c.pending ?? null) } : c,
    ),
  }))
}

/** Puts the turn's privacy routing on the last user message. */
function markPrompt(set: StoreSet, sessionId: string, routing: PrivacyRouting) {
  set((s) => ({
    sessions: s.sessions.map((c) => {
      if (c.id !== sessionId) return c
      const at = c.messages.map((m) => m.role).lastIndexOf('user')
      if (at < 0) return c
      return { ...c, messages: c.messages.map((m, i) => (i === at ? { ...m, routing } : m)) }
    }),
  }))
}

export function patchMessage(set: StoreSet, sessionId: string, messageId: string, fn: (m: Message) => Message) {
  set((s) => ({
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? { ...c, messages: c.messages.map((m) => (m.id === messageId ? fn(m) : m)) }
        : c,
    ),
  }))
}

/** Deducts on completion; nothing is held up front. */
export function chargeCredits(set: StoreSet, credits: number) {
  set((s) => ({
    user: s.user ? { ...s.user, creditsUsed: s.user.creditsUsed + credits } : s.user,
  }))
}
