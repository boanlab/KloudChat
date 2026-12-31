import { ApiError, artifactsApi, errorMessage, sessionsApi } from '@/lib/api'
import { forgetStoredDraft } from '@/lib/drafts'
import { LeaveCancelled, leaveOffice, officeDirty } from '@/lib/officeGuard'
import { findUnsent, forgetUnsent, keepUnsent, unsentId } from '@/lib/unsentSessions'
import type { Session } from '@/types'
import {
  changedSettings,
  createdWith,
  creatingSessions,
  holdUnsent,
  openingSessions,
  queueSessionPersistence,
  startingTemplate,
  unsentPatches,
} from '@/store/conversations'
import { holdDelete, withoutKey } from '@/store/deletes'
import { watchForTheAnswer } from '@/store/detachedTurns'
import { SIDEBAR_SESSIONS, loads, rowFetchedAt, touchWorkspace } from '@/store/loads'
import { listedSession, toArtifact, toSession } from '@/store/rows'
import { tr } from '@/store/state'
import type { State, StoreGet, StoreSet } from '@/store/state'

export const conversationsSlice = (set: StoreSet, get: StoreGet) => ({
  goneSessions: {},
  sessionsFailed: false,
  sessions: [],
  activeSessionId: null,
  running: {},
  setSessionModel: async (sessionId, modelId) => {
    if (holdUnsent(set, get, sessionId, { model: modelId })) return
    const previous = get().sessions.find((session) => session.id === sessionId)
    set((s) => ({
      sessions: s.sessions.map((c) =>
        c.id === sessionId ? { ...c, model: modelId } : c,
      ),
    }))
    try {
      await queueSessionPersistence(sessionId, () =>
        sessionsApi
          .update(sessionId, { model: modelId })
          .then(() => undefined),
      )
    } catch {
      const current = get().sessions.find((session) => session.id === sessionId)
      if (previous && current?.model === modelId) {
        set((s) => ({
          sessions: s.sessions.map((session) =>
            session.id === sessionId ? previous : session,
          ),
        }))
      }
      void get().loadSessions()
    }
  },
  setSessionLocalOnly: async (sessionId, localOnly) => {
    if (holdUnsent(set, get, sessionId, { localOnly })) return
    const previous = get().sessions.find((session) => session.id === sessionId)?.localOnly ?? false
    const put = (value: boolean) => set((s) => ({
      sessions: s.sessions.map((session) =>
        session.id === sessionId ? { ...session, localOnly: value } : session,
      ),
    }))
    put(localOnly)
    try {
      await queueSessionPersistence(sessionId, () =>
        sessionsApi.update(sessionId, { localOnly }).then(() => undefined),
      )
    } catch (error) {
      put(previous)
      throw error
    }
  },
  setActiveSession: (id) => {
    const session = id ? get().sessions.find((s) => s.id === id) : null
    // Media shown in the transcript does not open the panel; sessions without messages still do.
    const shownInTranscript =
      (session?.kind === 'image' || session?.kind === 'av') && session.messageCount > 0
    const artifactId = shownInTranscript ? null : (session?.artifactId ?? null)
    set({ activeSessionId: id, openArtifactId: artifactId })
    // The panel needs the whole document, not the listing's card.
    const held = artifactId ? get().artifacts.find((a) => a.id === artifactId) : null
    if (artifactId && (!held || held.partial)) void get().refreshArtifact(artifactId)
  },
  loadSessions: async () => {
    const owner = get().user?.id
    const epoch = get().accountEpoch
    const ownsAccount = () => owner === get().user?.id && epoch === get().accountEpoch
    // A row fetched on its own after the list was asked for is newer than the list's snapshot.
    const asked = loads.rowsFetched
    try {
      const rows = await sessionsApi.list({ limit: SIDEBAR_SESSIONS })
      if (!ownsAccount()) return
      // A full page leaves older conversations unlisted: rows held from elsewhere (a project, an
      // opened link) older than the page's last are kept, not taken for deleted.
      const unpinned = rows.filter((row) => !row.pinned)
      const oldest = unpinned.length >= SIDEBAR_SESSIONS ? unpinned.at(-1)?.updatedAt : undefined
      const beyondPage = (c: Session) => !!oldest && !c.pinned && +new Date(c.updatedAt) < +new Date(oldest)
      set((s) => ({
        sessionsFailed: false,
        // The list carries no transcripts, so held messages are kept; unsent ones are the browser's.
        sessions: [
          ...s.sessions.filter((c) => !rows.some((row) => row.id === c.id) &&
            (c.unsent || beyondPage(c) || (rowFetchedAt.get(c.id) ?? 0) > asked)),
          // Deleted here and still in the undo window: the server lists it until the request goes.
          ...rows.filter((row) => s.goneSessions[row.id] !== 'deleted')
            .map((row) => listedSession(row, s.sessions.find((c) => c.id === row.id))),
        ],
      }))
    } catch {
      // The held list stays; the sidebar offers 다시 시도.
      if (ownsAccount()) set({ sessionsFailed: true })
    }
  },
  loadProjectSessions: async (projectId) => {
    const owner = get().user?.id
    const epoch = get().accountEpoch
    const rows = await sessionsApi.list({ projectId })
    if (owner !== get().user?.id || epoch !== get().accountEpoch) return
    set((s) => ({
      sessions: [
        // Held rows of this project the server no longer lists have left it or gone.
        ...s.sessions.filter((c) => !rows.some((row) => row.id === c.id) &&
          (c.projectId !== projectId || c.unsent)),
        ...rows.filter((row) => s.goneSessions[row.id] !== 'deleted')
          .map((row) => listedSession(row, s.sessions.find((c) => c.id === row.id))),
      ],
    }))
  },
  openSession: (id) => {
    // One request per conversation at a time: the boot's early fetch and the page's own share it.
    const pending = openingSessions.get(id)
    if (pending) return pending
    const started = get().fetchSession(id).finally(() => openingSessions.delete(id))
    openingSessions.set(id, started)
    return started
  },
  fetchSession: async (id) => {
    const owner = get().user?.id
    const epoch = get().accountEpoch
    const ownsAccount = () => owner === get().user?.id && epoch === get().accountEpoch
    const accountSet: StoreSet = (patch) => { if (ownsAccount()) set(patch) }
    if (get().sessions.find((c) => c.id === id)?.unsent) return true
    // Deleted in this tab (maybe still in its undo window): not fetched back.
    if (get().goneSessions[id] === 'deleted') return false
    // Opened before a reload and never sent: nothing on the server yet.
    const kept = findUnsent(owner, id)
    if (kept) {
      set((s) => ({ sessions: [{ ...kept, messages: [], unsent: true }, ...s.sessions.filter((c) => c.id !== id)] }))
      return true
    }
    let row: Awaited<ReturnType<typeof sessionsApi.get>>
    try {
      row = await sessionsApi.get(id)
    } catch (err) {
      // Deleted or not ours: the page says so instead of offering a retry; the network: retried.
      if (err instanceof ApiError && (err.status === 404 || err.status === 403) && ownsAccount()) {
        set((s) => ({ goneSessions: { ...s.goneSessions, [id]: 'missing' } }))
      }
      return false
    }
    // Deleted while the request was in flight.
    if (get().goneSessions[id] === 'deleted') return false
    try {
      if (!ownsAccount()) return true
      const session = toSession(row)
      rowFetchedAt.set(id, ++loads.rowsFetched)
      set((s) => ({
        sessions: s.sessions.some((c) => c.id === id)
          ? s.sessions.map((c) => (c.id === id ? session : c))
          : [session, ...s.sessions],
      }))

      // A turn still running server-side is polled until its answer lands.
      void watchForTheAnswer(accountSet, get, id)

      // Artifacts the transcript names by id must be in the store.
      const wanted = new Set<string>()
      if (session.artifactId) wanted.add(session.artifactId)
      for (const m of session.messages) for (const a of m.artifactIds ?? []) wanted.add(a)
      const missing = [...wanted].filter((a) => !get().artifacts.some((x) => x.id === a))
      if (missing.length === 0) return true
      const rows = await Promise.all(missing.map((a) => artifactsApi.get(a).catch(() => null)))
      if (!ownsAccount()) return true
      const found = rows.filter((r) => r !== null).map(toArtifact)
      // the same pictures may have come in with the gallery meanwhile
      if (found.length) {
        set((s) => ({ artifacts: [...found, ...s.artifacts.filter((a) => !found.some((f) => f.id === a.id))] }))
      }
    } catch {
      // The transcript is in; an artifact lookup that broke is not a failed load.
    }
    return true
  },
  newSession: async (
    kind,
    { projectId = null, agentId = null, model } = {},
  ) => {
    // the panel closes for the new conversation: its document's unsaved edits are asked about first
    if (get().openArtifactId && officeDirty() && !(await leaveOffice())) throw new LeaveCancelled()
    // Held in the browser: the server row comes with the first send (`ensureSession`).
    const state = get()
    const agent = state.agents.find((a) => a.id === agentId)
    const now = new Date().toISOString()
    const session: Session = {
      id: unsentId(), kind, title: tr('새 작업'), projectId, agentId, pipelineId: null,
      // A session model outranks the agent's, so an agent that pins one gets none here.
      model: model ?? (agent?.model ? '' : (state.modelByKind[kind] ?? '')),
      // the home screen's chip goes with the conversation it starts
      reasoningMode: state.reasoningPick[kind] && state.reasoningPick[kind] !== 'auto'
        ? state.reasoningPick[kind] : null,
      createdAt: now, updatedAt: now, pinned: false, messages: [], preview: null,
      messageCount: 0, made: null, artifactId: null, pending: null, skillIds: [],
      renderTemplateId: startingTemplate(state, kind, agent, projectId), unsent: true,
    }
    keepUnsent(state.user?.id, session)
    set((s) => ({
      reasoningPick: { ...s.reasoningPick, [kind]: undefined },
      sessions: [session, ...s.sessions],
      activeSessionId: session.id,
      openArtifactId: null,
    }))
    return session.id
  },
  ensureSession: (id) => {
    const row = get().sessions.find((c) => c.id === id)
    if (!row?.unsent) return Promise.resolve(id)
    const pending = creatingSessions.get(id)
    if (pending) return pending
    const owner = get().user?.id
    const started = (async () => {
      touchWorkspace()
      const firstSent = createdWith.get(id) ?? row
      createdWith.set(id, firstSent)
      let made = await sessionsApi.create({
        id, kind: row.kind, projectId: row.projectId, agentId: row.agentId,
        model: row.model || null,
        localOnly: row.localOnly ?? false,
        reasoningMode: row.reasoningMode ?? null,
      })
      // What the first request did not carry: set beside it, or changed since. An earlier attempt
      // whose answer was lost may have made the row, so that one's settings are the base.
      let sent = firstSent
      for (;;) {
        const now = get().sessions.find((c) => c.id === id) ?? sent
        const held = unsentPatches.get(id)
        const patch = { ...held, ...changedSettings(sent, now) }
        if (!Object.keys(patch).length) break
        unsentPatches.delete(id)
        try {
          made = await sessionsApi.update(made.id, patch)
        } catch (err) {
          // settings are compared again on the next try; only the held ones have no other copy
          unsentPatches.set(id, { ...held, ...unsentPatches.get(id) })
          throw err
        }
        sent = now
        createdWith.set(id, now)
      }
      createdWith.delete(id)
      rowFetchedAt.set(made.id, ++loads.rowsFetched)
      forgetUnsent(owner, id)
      if (owner !== get().user?.id) return made.id
      const held = get().sessions.find((c) => c.id === id)
      const session = toSession(made, held?.messages ?? [])
      set((s) => ({
        sessions: s.sessions.some((c) => c.id === id)
          ? s.sessions.filter((c) => c.id !== session.id || c.id === id).map((c) => (c.id === id ? session : c))
          : [session, ...s.sessions.filter((c) => c.id !== session.id)],
        activeSessionId: s.activeSessionId === id ? session.id : s.activeSessionId,
        projects: session.projectId
          ? s.projects.map((p) =>
              p.id === session.projectId && !p.sessionIds.includes(session.id)
                ? { ...p, sessionIds: [session.id, ...p.sessionIds] }
                : p,
            )
          : s.projects,
      }))
      return session.id
    })().finally(() => creatingSessions.delete(id))
    creatingSessions.set(id, started)
    return started
  },
  moveSessionToProject: async (id, projectId) => {
    if (holdUnsent(set, get, id, { projectId })) return
    set((s) => ({
      sessions: s.sessions.map((c) => (c.id === id ? { ...c, projectId } : c)),
    }))
    await sessionsApi.update(id, { projectId }).catch(() => get().loadSessions())
  },
  renameSession: async (id, title) => {
    if (holdUnsent(set, get, id, { title }, { title })) return
    set((s) => ({ sessions: s.sessions.map((c) => (c.id === id ? { ...c, title } : c)) }))
    await sessionsApi.update(id, { title }).catch(() => get().loadSessions())
  },
  setSessionSkills: async (id, skillIds) => {
    if (holdUnsent(set, get, id, { skillIds }, { skillIds })) return
    set((s) => ({ sessions: s.sessions.map((c) => (c.id === id ? { ...c, skillIds } : c)) }))
    await sessionsApi.update(id, { skillIds }).catch(() => get().loadSessions())
  },
  deleteSessions: async (payload) => {
    const before = get().sessions.map((c) => c.id)
    const { deleted } = await sessionsApi.deleteMany(payload)
    const asked = new Set(payload.ids ?? [])
    if (asked.size) set((s) => ({ sessions: s.sessions.filter((c) => !asked.has(c.id)) }))
    // `all` is resolved server-side. The artifacts those conversations made went with them.
    await get().loadSessions()
    const left = new Set(get().sessions.map((c) => c.id))
    set((s) => ({
      goneSessions: {
        ...s.goneSessions,
        ...Object.fromEntries(before.filter((id) => !left.has(id)).map((id) => [id, 'deleted' as const])),
      },
      activeSessionId: null,
    }))
    await get().loadArtifacts()
    return deleted
  },
  deleteSession: async (id, opts) => {
    if (get().sessions.find((c) => c.id === id)?.unsent && !creatingSessions.has(id)) {
      unsentPatches.delete(id)
      forgetUnsent(get().user?.id, id)
      forgetStoredDraft(get().user?.id, id)
      set((s) => ({
        sessions: s.sessions.filter((c) => c.id !== id),
        activeSessionId: s.activeSessionId === id ? null : s.activeSessionId,
      }))
      return
    }
    touchWorkspace()
    const before = get()
    const owner = before.user?.id
    const row = before.sessions.find((c) => c.id === id)
    const artifacts = before.artifacts.filter((a) => a.sessionId === id)
    const projectIds = before.projects.filter((p) => p.sessionIds.includes(id)).map((p) => p.id)
    set((s) => ({
      sessions: s.sessions.filter((c) => c.id !== id),
      // An open page leaves it, and no fetch brings it back during the undo window.
      goneSessions: { ...s.goneSessions, [id]: 'deleted' },
      activeSessionId: s.activeSessionId === id ? null : s.activeSessionId,
      projects: s.projects.map((p) => ({
        ...p,
        sessionIds: p.sessionIds.filter((x) => x !== id),
      })),
      // What the conversation made goes with it.
      artifacts: s.artifacts.filter((a) => a.sessionId !== id),
    }))
    const putBack = () =>
        set((s) => ({
          sessions: row && !s.sessions.some((c) => c.id === id) ? [row, ...s.sessions] : s.sessions,
          goneSessions: withoutKey(s.goneSessions, id),
          artifacts: [
            ...artifacts.filter((a) => !s.artifacts.some((x) => x.id === a.id)),
            ...s.artifacts,
          ],
          projects: s.projects.map((p) =>
            projectIds.includes(p.id) && !p.sessionIds.includes(id)
              ? { ...p, sessionIds: [id, ...p.sessionIds] }
              : p,
          ),
        }))
    // Gone from the screen now; the request follows after the undo window.
    await holdDelete(set, get, {
      label: row?.title || tr('대화'),
      restore: putBack,
      commit: () =>
        sessionsApi.remove(id, opts).then(
          () => forgetStoredDraft(owner, id),
          (err: unknown) => {
            // already gone on the server
            if (err instanceof ApiError && err.status === 404) return
            if (owner !== get().user?.id) {
              // signed out meanwhile: the next list says whether it is there
              set((s) => ({ goneSessions: withoutKey(s.goneSessions, id) }))
              return
            }
            putBack()
            set({ notice: errorMessage(err, tr('대화를 삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
            return get().loadSessions()
          },
        ),
    })
  },
  togglePinSession: async (id) => {
    const pinned = !get().sessions.find((c) => c.id === id)?.pinned
    if (holdUnsent(set, get, id, { pinned }, { pinned })) return
    set((s) => ({ sessions: s.sessions.map((c) => (c.id === id ? { ...c, pinned } : c)) }))
    await sessionsApi.update(id, { pinned }).catch(() => get().loadSessions())
  },
  setSessionReasoning: async (id, mode) => {
    const reasoningMode = mode === 'auto' ? null : mode
    if (holdUnsent(set, get, id, { reasoningMode })) return
    set((s) => ({ sessions: s.sessions.map((c) => (c.id === id ? { ...c, reasoningMode } : c)) }))
    await sessionsApi.update(id, { reasoningMode: mode }).catch(() => get().loadSessions())
  },
}) satisfies Partial<State>
