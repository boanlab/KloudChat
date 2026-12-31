/** Turns that go on without a stream here. */
import { sessionsApi } from '@/lib/api'
import { beginRun, endRun } from '@/store/conversations'
import { toSession } from '@/store/rows'
import type { StoreGet, StoreSet } from '@/store/state'

/** How long a turn may still be running with no stream here: the server's own limit and a little. */
const DETACHED_TURN_MS = 16 * 60_000

/** Polls a transcript ending on a user message until answered, the person leaves, or the turn's
 *  time passes (then the question says 「중단됨」 with a resend). */
export async function watchForTheAnswer(set: StoreSet, get: StoreGet, sessionId: string) {
  const answered = () => {
    const session = get().sessions.find((c) => c.id === sessionId)
    // A plan waiting on the person (outline, questions) is the turn's answer, not a turn in flight.
    if (session?.pending) return true
    const messages = session?.messages ?? []
    const last = messages[messages.length - 1]
    // A question already marked failed has nothing on its way.
    return !last || last.role !== 'user' || !!last.failure
  }
  if (answered() || get().running[sessionId]) return

  let cancelled = false
  let timedOut = false
  beginRun(set, sessionId, () => { cancelled = true })

  try {
    for (let waited = 0; waited < DETACHED_TURN_MS; waited += 3_000) {
      await new Promise((done) => setTimeout(done, 3_000))
      if (cancelled || get().activeSessionId !== sessionId) return

      const row = await sessionsApi.get(sessionId).catch(() => null)
      if (!row) continue
      const fresh = toSession(row)
      const last = fresh.messages[fresh.messages.length - 1]
      if (!fresh.pending && last?.role === 'user' && !last.failure) continue
      set((state) => ({
        sessions: state.sessions.map((session) => session.id === sessionId ? fresh : session),
      }))
      return
    }
    timedOut = true
  } finally {
    endRun(set, sessionId)
  }
  if (timedOut) await giveUpOnDetachedTurn(set, get, sessionId)
}

/** Gives up on a dropped turn: the question says 「중단됨」 with a resend, after one last read in
 *  case the answer just landed. */
async function giveUpOnDetachedTurn(set: StoreSet, get: StoreGet, sessionId: string, draftId?: string) {
  const row = await sessionsApi.get(sessionId).catch(() => null)
  if (get().activeSessionId !== sessionId || get().running[sessionId]) return
  const fresh = row ? toSession(row) : null
  set((state) => ({
    sessions: state.sessions.map((session) => {
      if (session.id !== sessionId) return session
      const base = fresh ?? session
      const at = base.messages.map((m) => m.role).lastIndexOf('user')
      const question = base.messages[at]
      // answered, waiting on the person, or already marked: nothing to give up on
      if (!question || base.pending || question.failure || !question.persisted) return base
      if (fresh && at < fresh.messages.length - 1) return base
      return {
        ...base,
        messages: [...base.messages.slice(0, at), { ...question, failure: 'interrupted' as const }],
      }
    }),
    artifacts: draftId ? state.artifacts.filter((a) => a.id !== draftId) : state.artifacts,
  }))
}

/** Response dropped while the detached turn works: poll the transcript and replace the provisional error once durable. */
export async function watchForDetachedAnswer(set: StoreSet, get: StoreGet, sessionId: string) {
  for (let waited = 0; waited < DETACHED_TURN_MS; waited += 3_000) {
    await new Promise((done) => setTimeout(done, 3_000))
    if (get().activeSessionId !== sessionId || get().running[sessionId]) return
    const row = await sessionsApi.get(sessionId).catch(() => null)
    if (!row) continue
    const fresh = toSession(row)
    const last = fresh.messages[fresh.messages.length - 1]
    const settled = Boolean(
      fresh.pending || !last || last.role === 'assistant' || last.failure,
    )
    if (!settled) continue
    set((state) => ({
      sessions: state.sessions.map((session) => session.id === sessionId ? fresh : session),
    }))
    return
  }
  await giveUpOnDetachedTurn(set, get, sessionId)
}

/** A report/deck response dropped while the turn writes on: shown running, polled, then opened. */
export async function watchForDetachedDocument(set: StoreSet, get: StoreGet, sessionId: string, draftId: string) {
  let cancelled = false
  let timedOut = false
  // The stop button stays: it stops the turn on the server (`stopStreaming`) and ends the watch.
  beginRun(set, sessionId, () => { cancelled = true })
  try {
    // Documents take longer than answers; the server's claim on the turn is kept while it writes.
    for (let waited = 0; waited < 1_800_000; waited += 3_000) {
      await new Promise((done) => setTimeout(done, 3_000))
      if (cancelled || get().activeSessionId !== sessionId) return
      const row = await sessionsApi.get(sessionId).catch(() => null)
      if (!row) continue
      const fresh = toSession(row)
      const last = fresh.messages[fresh.messages.length - 1]
      // An approved outline stays pending while it is written: only the transcript says it ended.
      if (last?.role === 'user' && !last.failure) continue
      const made = fresh.artifactId
      if (made) await Promise.all([get().loadArtifacts(), get().refreshArtifact(made)])
      set((state) => ({
        sessions: state.sessions.map((session) => session.id === sessionId ? fresh : session),
        artifacts: state.artifacts.filter((a) => a.id !== draftId),
        openArtifactId: state.openArtifactId === draftId ? made : state.openArtifactId,
      }))
      return
    }
    timedOut = true
  } finally {
    endRun(set, sessionId)
  }
  if (timedOut) await giveUpOnDetachedTurn(set, get, sessionId, draftId)
}
