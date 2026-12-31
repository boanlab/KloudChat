import { PrivacyDecisionError, errorCode, errorMessage, sessionsApi } from '@/lib/api'
import { refusalSentence, refusedBeforeWrite, withRetryWait } from '@/lib/failures'
import { LeaveCancelled } from '@/lib/officeGuard'
import { searchCardOf } from '@/lib/privacy'
import { uid } from '@/lib/utils'
import type { Message, Session, SessionKind } from '@/types'
import {
  earlierAnswers,
  handToTheComposer,
  officeReport,
  sentWith,
  waitForSessionPersistence,
} from '@/store/conversations'
import { streamDeck, streamReport } from '@/store/documentTurns'
import { loads, rowFetchedAt } from '@/store/loads'
import { dropMediaTurn } from '@/store/mediaTurns'
import { effectiveModelId } from '@/store/models'
import { toSession } from '@/store/rows'
import { tr } from '@/store/state'
import type { State, StoreGet, StoreSet } from '@/store/state'
import { ChatSendRecoveryError, streamTurn } from '@/store/turns'

export const turnsSlice = (set: StoreSet, get: StoreGet) => ({
  messageEdit: null,
  messageEditBusy: false,
  setMessageEditBusy: (messageEditBusy) => set({ messageEditBusy }),
  clearMessageEdit: () => set({ messageEdit: null }),
  editMessage: (sessionId, messageId) => {
    const state = get()
    const session = state.sessions.find((row) => row.id === sessionId)
    if (session?.kind !== 'chat' || state.running[sessionId] || state.messageEditBusy) return
    if (!session.messages.some((message) => message.id === messageId && message.role === 'user' && message.persisted)) return
    set({ messageEdit: { sessionId, messageId } })
  },
  handOff: async (fromSessionId, kind, text, opts = {}) => {
    const owner = get().user?.id
    const epoch = get().accountEpoch
    const result = await sessionsApi.handoff(fromSessionId, kind, opts.outputFormat)
    if (!owner || owner !== get().user?.id || epoch !== get().accountEpoch || !get().authenticated) {
      throw new Error('account_changed')
    }
    const row = toSession(result.session, [])
    set((state) => ({
      sessions: [row, ...state.sessions.filter((c) => c.id !== row.id)],
      projects: row.projectId
        ? state.projects.map((p) =>
            p.id === row.projectId ? { ...p, sessionIds: [row.id, ...p.sessionIds] } : p,
          )
        : state.projects,
    }))
    const files = [...result.attachments, ...(opts.attachments ?? [])]
      .filter((file, at, all) => all.findIndex((other) => other.id === file.id) === at)
    return get().send(row.id, kind, text, {
      projectId: row.projectId,
      webSearch: opts.webSearch,
      attachments: files.map((file) => file.id),
      attachmentNames: files.map((file) => file.name),
      attachmentRoles: opts.attachmentRoles,
      activatedSkillIds: opts.activatedSkillIds,
      // The file asked for on the hand-off, as the server settled it; the first turn carries it.
      outputFormat: result.outputFormat ?? opts.outputFormat,
      onSession: opts.onSession,
    })
  },
  forkBeforeMessage: async (sessionId, messageId) => {
    const owner = get().user?.id
    const epoch = get().accountEpoch
    const result = await sessionsApi.forkBeforeMessage(sessionId, messageId)
    if (!owner || owner !== get().user?.id || epoch !== get().accountEpoch || !get().authenticated) {
      throw new Error('account_changed')
    }
    const fork = toSession(result.session)
    rowFetchedAt.set(fork.id, ++loads.rowsFetched)
    set((state) => ({ sessions: [fork, ...state.sessions.filter((row) => row.id !== fork.id)] }))
    return { sessionId: fork.id, attachments: result.attachments, attachmentIdMap: result.attachmentIdMap }
  },
  answerSearchConsent: async (sessionId, messageId, answer) => {
    const questionOf = (session: Session | undefined) => {
      const at = session?.messages.findIndex((m) => m.id === messageId) ?? -1
      for (let i = at - 1; i >= 0; i--) if (session!.messages[i].role === 'user') return session!.messages[i]
      return undefined
    }
    let session = get().sessions.find((s) => s.id === sessionId)
    if (!session || get().running[sessionId]) return
    if (!questionOf(session)?.persisted) {
      // A question sent from this tab keeps its provisional id until the transcript is read back.
      const fresh = toSession(await sessionsApi.get(sessionId))
      set((state) => ({ sessions: state.sessions.map((s) => (s.id === sessionId ? fresh : s)) }))
      session = fresh
    }
    const question = questionOf(session)
    const card = session.messages.find((m) => m.id === messageId)
    // Answered meanwhile (another tab, a reload): the transcript now says so.
    if (!question || searchCardOf(card ?? {})?.status !== 'pending') return
    await get().send(sessionId, session.kind, question.content, {
      retryOf: question.id,
      searchConsent: { ...answer, messageId },
    })
  },
  /** Entry point for all five surfaces; image and av hand off to their media paths. */
  sendOrSay: async (sessionId, kind, text, opts) => {
    try {
      return await get().send(sessionId, kind, text, opts)
    } catch (err) {
      const at = err instanceof PrivacyDecisionError ? err.sessionId ?? sessionId : sessionId
      if (err instanceof PrivacyDecisionError && at) {
        // the choice is made where messages are written: the text goes there
        set({ composerRestore: { sessionId: at, value: text, attachments: [], activatedSkillIds: [],
          error: tr('개인정보가 있어 처리 방법을 선택해야 합니다. 입력창에서 다시 보내세요.') } })
      } else if (refusedBeforeWrite(err)) {
        // rolled back with nothing left in the transcript: said here
        const fallback = tr('요청을 보내지 못했습니다. 잠시 뒤 다시 시도하세요.')
        set({ notice: withRetryWait(refusalSentence(errorCode(err), tr) ?? errorMessage(err, fallback), err, tr) })
      } else if (!(err instanceof LeaveCancelled) && !get().sessions.find((c) => c.id === sessionId)?.messages.length) {
        // the conversation itself was never made: no failure box to show it in
        set({ notice: errorMessage(err, tr('요청을 보내지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
      }
      return null
    }
  },
  send: async (sessionId, kind, text, opts = {}) => {
    const owner = get().user?.id
    const epoch = get().accountEpoch
    const ownsAccount = () => owner === get().user?.id && epoch === get().accountEpoch
    // Retry resends the original options; the output file format is kept server-side (`turnOptions.outputFormat`).
    const again = opts.retryOf ? sentWith.get(opts.retryOf) : undefined
    if (again) {
      const { outputFormat: _kept, ...rest } = again
      opts = { ...rest, ...opts }
    }
    const fresh = sessionId ? null : await get().newSession(kind, { projectId: opts.projectId ?? null })
    let id: string
    try {
      id = await get().ensureSession(sessionId ?? fresh!)
    } catch (error) {
      if (fresh) void get().deleteSession(fresh)
      throw error
    }
    await waitForSessionPersistence(id)
    if (!ownsAccount()) throw new Error('account_changed')
    // Chat keeps the originating composer until the first SSE event; other surfaces navigate at once.
    let accepted = false
    const acceptSession = () => {
      accepted = true
      if (ownsAccount()) opts.onSession?.(id)
    }
    // A report written as an office file is edited from here on through the chat's turn.
    // A sheet is made and changed by the chat turn's own sheet tools.
    const turnKind: SessionKind =
      kind === 'sheet' || (kind === 'report' && officeReport(get(), id)) ? 'chat' : kind
    if (turnKind !== 'chat') acceptSession()

    // Snapshot before the optimistic turn: a 4xx means nothing was stored, so it is rolled back.
    const before = get().sessions.find((session) => session.id === id)
    const beforeArtifactIds = new Set(get().artifacts.map((artifact) => artifact.id))
    const beforeOpenArtifactId = get().openArtifactId
    const now = new Date().toISOString()
    // An unresolved Agent default is not a request to override it with the surface default.
    const agentModelPending = before?.agentId && !before.model &&
      !get().agents.some((agent) => agent.id === before.agentId)
    const model =
      opts.model ??
      (agentModelPending ? '' : effectiveModelId(
        before,
        kind,
        get().agents,
        get().modelByKind,
      ))
    const userMsg: Message = {
      id: uid('m'),
      role: 'user',
      content: text,
      createdAt: now,
      attachments: opts.attachmentNames?.map((name, i) => ({
        id: opts.attachments?.[i],
        name,
        size: '',
        type: '',
      })),
    }

    // A retry replaces what failed under the question; a stale id falls back to appending.
    const retryOf =
      opts.retryOf && before?.messages.some((m) => m.id === opts.retryOf)
        ? opts.retryOf
        : undefined
    sentWith.set(retryOf ?? userMsg.id, {
      webSearch: opts.webSearch,
      attachments: opts.attachments,
      attachmentNames: opts.attachmentNames,
      attachmentRoles: opts.attachmentRoles,
      savedFormsOff: opts.savedFormsOff,
      activatedSkillIds: opts.activatedSkillIds,
      renderTemplateId: opts.renderTemplateId,
      approve: opts.approve,
      includeFigures: opts.includeFigures,
      outputFormat: opts.outputFormat,
      plan: opts.plan,
      answers: opts.answers,
    })
    const rerun = (messages: Message[]): Message[] => {
      const at = messages.findIndex((m) => m.id === retryOf)
      // The answer being rerun stays reachable behind the new one (‹ k/n ›).
      const kept = messages
        .slice(at + 1)
        // a search card is not an answer: it goes with its decision
        .filter((m) => m.role === 'assistant' && m.content && !m.failure && !m.error &&
          searchCardOf(m)?.status !== 'pending')
        .flatMap((m) => [
          ...(m.superseded ?? []),
          { id: m.id, content: m.content, model: m.model, usage: m.usage, createdAt: m.createdAt },
        ])
      if (retryOf && kept.length) earlierAnswers.set(retryOf, kept)
      return [
        ...messages.slice(0, at),
        { ...messages[at], failure: undefined, error: undefined },
      ]
    }

    set((s) => ({
      sessions: s.sessions.map((c) =>
        c.id === id
          // `model` is not written back: empty means "deferring to the agent".
          ? {
              ...c,
              title: c.messages.length === 0 ? text.slice(0, 40) : c.title,
              updatedAt: now,
              messages: retryOf ? rerun(c.messages) : [...c.messages, userMsg],
              ...(opts.renderTemplateId ? { renderTemplateId: opts.renderTemplateId } : {}),
            }
          : c,
      ),
    }))

    const turnSet: StoreSet = opts.reconcileBeforeRetry
      ? (patch) => { if (ownsAccount()) set(patch) }
      : set
    const perform = async () => {
      if (turnKind === 'report') {
        await streamReport(
          set,
          get,
          id,
          text,
          model,
          opts.activatedSkillIds,
          {
            approve: opts.approve,
            answers: opts.answers,
            webSearch: opts.webSearch,
            includeFigures: opts.includeFigures,
            outputFormat: opts.outputFormat,
            attachments: opts.attachments,
            attachmentRoles: opts.attachmentRoles,
            savedFormsOff: opts.savedFormsOff,
            plan: opts.plan,
            renderTemplateId: opts.renderTemplateId,
            retryOf: opts.searchConsent ? retryOf : undefined,
            searchConsent: opts.searchConsent,
          },
        )
        return id
      }

      if (kind === 'slides') {
        await streamDeck(
          set,
          get,
          id,
          text,
          model,
          opts.activatedSkillIds,
          {
            approve: opts.approve,
            answers: opts.answers,
            webSearch: opts.webSearch,
            includeFigures: opts.includeFigures,
            // PowerPoint picked: the server makes the file this turn fills.
            outputFormat: opts.outputFormat,
            attachments: opts.attachments,
            attachmentRoles: opts.attachmentRoles,
            savedFormsOff: opts.savedFormsOff,
            plan: opts.plan,
            renderTemplateId: opts.renderTemplateId,
            retryOf: opts.searchConsent ? retryOf : undefined,
            searchConsent: opts.searchConsent,
          },
        )
        return id
      }

      if (kind === 'image') {
        // `generateImages` puts up its own turn; drop the optimistic bubble.
        dropMediaTurn(set, id, userMsg.id)
        await get().generateImages(id, text, { projectId: opts.projectId ?? null })
        return id
      }

      if (turnKind !== 'chat') {
        handToTheComposer(set, text)
        return id
      }

      if (get().running[id]) return id

      await streamTurn(turnSet, get, id, text, model, {
        model: opts.model,
        answers: opts.answers,
        retryOf,
        webSearch: opts.webSearch,
        attachments: opts.attachments,
        attachmentNames: opts.attachmentNames,
        attachmentRoles: opts.attachmentRoles,
        savedFormsOff: opts.savedFormsOff,
        activatedSkillIds: opts.activatedSkillIds,
        privacyAction: opts.privacyAction,
        privacyDecisionToken: opts.privacyDecisionToken,
        privacyModelId: opts.privacyModelId,
        searchConsent: opts.searchConsent,
        onAccepted: acceptSession,
      })
      return id
    }

    try {
      return await perform()
    } catch (err) {
      if (!ownsAccount()) throw err
      if (err instanceof PrivacyDecisionError) err.sessionId = id
      if (refusedBeforeWrite(err) && before) {
        set((state) => ({
          sessions: state.sessions.map((session) =>
            session.id === id ? before : session,
          ),
          artifacts: state.artifacts.filter(
            (artifact) =>
              beforeArtifactIds.has(artifact.id) ||
              artifact.sessionId !== id ||
              !artifact.id.startsWith('a_'),
          ),
          openArtifactId: beforeOpenArtifactId,
        }))
      } else if (turnKind === 'chat' && opts.reconcileBeforeRetry && !accepted && before) {
        const stored = await sessionsApi.get(id).catch(() => null)
        if (!ownsAccount()) throw err
        const fresh = stored ? toSession(stored) : null
        // Only an exact stored prefix proves that this failed request added no turn.
        const unchanged = fresh && !fresh.pending &&
          fresh.messages.length === before.messages.length &&
          fresh.messages.every((message, index) => message.id === before.messages[index].id &&
            message.role === before.messages[index].role && message.content === before.messages[index].content)
        if (fresh) set((state) => ({ sessions: state.sessions.map((row) => row.id === id ? fresh : row) }))
        if (unchanged) throw err
        acceptSession()
        throw new ChatSendRecoveryError(fresh ? 'stored' : 'unknown')
      } else if (turnKind === 'chat') {
        // Other failures may already have server-side output; keep the session reachable.
        acceptSession()
      }
      throw err
    }
  },
  rerunStage: async (sessionId, runId, stage, answers) => {
    const session = get().sessions.find((c) => c.id === sessionId)
    if (!session || get().running[sessionId]) return
    const rerun = { runId, fromStage: stage.name, label: stage.label, answers }
    const model = effectiveModelId(session, session.kind, get().agents, get().modelByKind)
    if (session.kind === 'slides') await streamDeck(set, get, sessionId, '', model, undefined, { rerun })
    else await streamReport(set, get, sessionId, '', model, undefined, { rerun })
  },
  stopStreaming: (sessionId) => {
    // A closed response is not a server stop: wait for the acknowledgement, with a timeout.
    const abort = get().running[sessionId]
    if (!abort) return
    const fallback = window.setTimeout(abort, 2_000)
    void sessionsApi.stop(sessionId).catch(() => undefined).finally(() => {
      window.clearTimeout(fallback)
      abort()
    })
  },
  /** Pressing the lit thumb withdraws it, so `null` travels as a value. */
  rateMessage: async (sessionId, messageId, rating) => {
    const before =
      get()
        .sessions.find((c) => c.id === sessionId)
        ?.messages.find((m) => m.id === messageId)?.liked ?? null
    const next = before === rating ? null : rating
    const show = (liked: 'up' | 'down' | null) =>
      set((s) => ({
        sessions: s.sessions.map((c) =>
          c.id === sessionId
            ? {
                ...c,
                messages: c.messages.map((m) => (m.id === messageId ? { ...m, liked } : m)),
              }
            : c,
        ),
      }))
    show(next)
    await sessionsApi.rate(messageId, next).catch(() => show(before))
  },
}) satisfies Partial<State>
