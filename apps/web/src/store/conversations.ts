/** Conversations not yet stored, their settings, and runs in flight. */
import { sessionsApi } from '@/lib/api'
import type { OpenArtifact } from '@/lib/api'
import { keepUnsent } from '@/lib/unsentSessions'
import type { Agent, Message, Session, SessionKind } from '@/types'
import { toSession } from '@/store/rows'
import type { SendOptions, State, StoreGet, StoreSet, UnsentPatch } from '@/store/state'

/** Send options per user message, for an immediate retry; the server persists the durable subset. */
export const sentWith = new Map<string, SendOptions>()

/** Answers a rerun is replacing, by question id, until the new answer row takes them. */
export const earlierAnswers = new Map<string, NonNullable<Message['superseded']>>()

/** Per-session PATCH queue for model/routing changes; a send waits for the latest one. */
const sessionPersistence = new Map<string, Promise<void>>()

/** Settings changed on an unsent conversation, applied right after it is created. */
export const unsentPatches = new Map<string, UnsentPatch>()

/** An unsent conversation as its first creation request carried it, until the server holds it all. */
export const createdWith = new Map<string, Session>()

/** One creation per unsent conversation, however many sends and uploads ask for it. */
export const creatingSessions = new Map<string, Promise<string>>()

/** Whether an unsent conversation is being created for a first message or file. */
export const conversationStarting = (id: string): boolean => creatingSessions.has(id)

export function queueSessionPersistence(sessionId: string, persist: () => Promise<void>): Promise<void> {
  const previous = sessionPersistence.get(sessionId) ?? Promise.resolve()
  const queued = previous.catch(() => undefined).then(persist)
  sessionPersistence.set(sessionId, queued)
  const cleanup = () => {
    if (sessionPersistence.get(sessionId) === queued) sessionPersistence.delete(sessionId)
  }
  void queued.then(cleanup, cleanup)
  return queued
}

export const noop = () => {}

/** Marks a session as having a turn in flight, with the abort for that turn. */
export function beginRun(set: StoreSet, sessionId: string, abort: () => void = noop) {
  set((s) => ({ running: { ...s.running, [sessionId]: abort } }))
}

/** Ends a session's run and reconciles the transcript with the server. */
export function endRun(set: StoreSet, sessionId: string) {
  set((s) => {
    if (!(sessionId in s.running)) return {}
    const { [sessionId]: _done, ...rest } = s.running
    return { running: rest }
  })
  void reconcileSession(set, sessionId)
}

/** Stored transcript over the on-screen one: the server decides messages and text; empty fields keep the screen's value. */
async function reconcileSession(set: StoreSet, sessionId: string) {
  const row = await sessionsApi.get(sessionId).catch(() => null)
  if (!row) return
  const fresh = toSession(row)
  set((s) => {
    const held = s.sessions.find((c) => c.id === sessionId)
    if (!held || sessionId in s.running) return {}
    // Pair by id, else by position: only chat adopts server ids, and a short server list is short at the end.
    const byId = new Map(held.messages.map((m) => [m.id, m]))
    const mineAt = (index: number) => held.messages[index]
    const paired = fresh.messages.map((message, index) => {
      const mine = byId.get(message.id) ?? mineAt(index)
      if (!mine || mine.role !== message.role) return message
      const overlay = Object.fromEntries(
        Object.entries(message).filter(([, value]) => {
          if (value === undefined || value === null) return false
          if (Array.isArray(value)) return value.length > 0
          if (typeof value === 'string') return value.length > 0
          return true
        }),
      )
      return { ...mine, ...overlay }
    })
    // Messages only the screen has stay.
    const extra = held.messages.slice(fresh.messages.length)
    const merged = { ...fresh, messages: [...paired, ...extra] }
    // No new object identity when nothing changed: `watchForTheAnswer` calls this on a timer.
    if (same(held, merged)) return {}
    return { sessions: s.sessions.map((c) => (c.id === sessionId ? merged : c)) }
  })
}

/** Whether a reconcile found anything worth writing. */
function same(held: Session, merged: Session): boolean {
  if (held.messages.length !== merged.messages.length) return false
  if (held.title !== merged.title) return false
  return held.messages.every((mine, index) => {
    const theirs = merged.messages[index]
    return (
      mine.id === theirs.id &&
      mine.role === theirs.role &&
      mine.content === theirs.content &&
      (mine.steps?.length ?? 0) === (theirs.steps?.length ?? 0) &&
      (mine.attachments?.length ?? 0) === (theirs.attachments?.length ?? 0)
    )
  })
}

export const openingSessions = new Map<string, Promise<boolean>>()

export async function waitForSessionPersistence(sessionId: string): Promise<void> {
  // Loop until the awaited promise is still the last one queued for this session.
  while (true) {
    const pending = sessionPersistence.get(sessionId)
    if (!pending) return
    await pending
    if (sessionPersistence.get(sessionId) === pending) return
  }
}

/** A prompt sent to a media surface through chat goes back to the composer, where its options live. */
export function handToTheComposer(set: StoreSet, text: string) {
  set({ draft: text, draftTo: null })
}

/* ── helpers ─────────────────────────────────────────────────────────── */

/** The panel's document once `sessionId`'s turn saved `made`: only the conversation on screen changes it. */
export function shownFor(s: State, sessionId: string, made: string): string | null {
  return s.activeSessionId === sessionId ? made : s.openArtifactId
}

export function showMade(set: StoreSet, sessionId: string, made: string) {
  set((s) => ({ openArtifactId: shownFor(s, sessionId, made) }))
}

/** Settings the creation request carries that differ between two states of an unsent conversation. */
export function changedSettings(sent: Session, now: Session): UnsentPatch {
  return {
    ...(now.model !== sent.model ? { model: now.model } : {}),
    ...((now.localOnly ?? false) !== (sent.localOnly ?? false) ? { localOnly: now.localOnly ?? false } : {}),
    ...(now.projectId !== sent.projectId ? { projectId: now.projectId } : {}),
    ...(now.reasoningMode !== sent.reasoningMode ? { reasoningMode: now.reasoningMode ?? 'auto' } : {}),
  }
}

/** Applies a change to a not-yet-created conversation and keeps it for creation; true if it was one (nothing to send). */
export function holdUnsent(set: StoreSet, get: StoreGet, id: string, change: Partial<Session>, patch?: UnsentPatch): boolean {
  const row = get().sessions.find((c) => c.id === id)
  if (!row?.unsent) return false
  const next = { ...row, ...change }
  set((s) => ({ sessions: s.sessions.map((c) => (c.id === id ? next : c)) }))
  if (patch) unsentPatches.set(id, { ...unsentPatches.get(id), ...patch })
  keepUnsent(get().user?.id, next)
  return true
}

/** The template a new conversation starts with: the agent's for this surface, else the project's. */
export function startingTemplate(state: State, kind: SessionKind, agent: Agent | undefined, projectId: string | null): string | null {
  const usable = (id: string | null | undefined) =>
    !!id && state.designTemplates.some((row) => row.id === id && row.surface === kind)
  if (usable(agent?.renderTemplateId)) return agent!.renderTemplateId!
  const fromProject = state.projects.find((p) => p.id === projectId)?.renderTemplates?.[kind]
  return usable(fromProject) ? fromProject! : null
}

/** A report written as an HWP or Word file: worked on from then on like a chat's office document
 *  (the server runs its turns as chat turns, `sessions.office._office_report`). */
export function officeReport(state: Pick<State, 'sessions' | 'artifacts'>, sessionId: string): boolean {
  const session = state.sessions.find((c) => c.id === sessionId)
  if (session?.kind !== 'report' || !session.artifactId) return false
  const kind = state.artifacts.find((a) => a.id === session.artifactId)?.kind
  return kind === 'hwp' || kind === 'docx'
}

/** Swaps the local answer id for the server's once `done` names it, so later ratings and choices resolve. */
export function adoptServerId(set: StoreSet, sessionId: string, localId: string, serverId: string) {
  if (localId === serverId) return
  set((s) => ({
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? { ...c, messages: c.messages.map((m) => (m.id === localId ? { ...m, id: serverId } : m)) }
        : c,
    ),
  }))
}

/** The panel's open document as a turn carries it (`openArtifact`), so server edits target it; local drafts are not sent. */
export function openTarget(get: StoreGet): OpenArtifact | undefined {
  const id = get().openArtifactId
  if (!id) return undefined
  const artifact = get().artifacts.find((a) => a.id === id)
  if (artifact?.draft) return undefined
  const version = get().artifactVersions[id] ?? artifact?.version
  return version ? { id, version } : { id }
}
