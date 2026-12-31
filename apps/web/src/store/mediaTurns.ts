/** Picture and audio turns on the transcript. */
import { uid } from '@/lib/utils'
import type { MediaTurn } from '@/types'
import type { StoreSet } from '@/store/state'
import { patchMessage } from '@/store/turns'

/** Optimistic prompt row plus an empty answer row. */
export function beginMediaTurn(set: StoreSet, sessionId: string, prompt: string, media: MediaTurn) {
  const promptId = uid('m')
  const answerId = uid('m')
  const now = new Date().toISOString()
  set((s) => ({
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? {
            ...c,
            title: c.messages.length === 0 ? prompt.slice(0, 40) : c.title,
            updatedAt: now,
            messages: [
              ...c.messages,
              { id: promptId, role: 'user' as const, content: prompt, createdAt: now, media },
              { id: answerId, role: 'assistant' as const, content: '', createdAt: now, media },
            ],
          }
        : c,
    ),
  }))
  return { promptId, answerId }
}

/** Attaches what came back to the answer row; the charge arrives with the server's copy of the turn. */
export function finishMediaTurn(
  set: StoreSet,
  sessionId: string,
  answerId: string,
  artifactIds: string[],
  short: boolean,
) {
  patchMessage(set, sessionId, answerId, (m) => ({
    ...m,
    artifactIds,
    // `short`: fewer pictures than asked for.
    failure: short ? ('interrupted' as const) : undefined,
  }))
}

/** Drops the empty answer row and marks the prompt as unanswered. */
export function failMediaTurn(
  set: StoreSet,
  sessionId: string,
  promptId: string,
  answerId: string,
  said: string,
) {
  set((s) => ({
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? {
            ...c,
            messages: c.messages
              .filter((m) => m.id !== answerId)
              .map((m) =>
                m.id === promptId ? { ...m, failure: 'no_answer' as const, error: said } : m,
              ),
          }
        : c,
    ),
  }))
}

/** Removes optimistic turns for a rejected request. */
export function dropMediaTurn(set: StoreSet, sessionId: string, ...ids: string[]) {
  set((s) => ({
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? { ...c, messages: c.messages.filter((m) => !ids.includes(m.id)) }
        : c,
    ),
  }))
}
