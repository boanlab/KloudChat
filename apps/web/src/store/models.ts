/** Which model a surface or conversation uses. */
import { auth } from '@/lib/api'
import type { Agent, ModelInfo, Preferences, ReasoningMode, Session, SessionKind } from '@/types'
import type { State, StoreGet } from '@/store/state'

/** Model picks of the signed-in account, from the server copy (`preferences.modelByKind`); nothing is kept in this browser. */
export function accountPicks(
  account: Partial<Record<SessionKind, string>> | undefined,
): Partial<Record<SessionKind, string>> {
  return { ...(account ?? {}) }
}

/** Keeps the picks on the account, the one copy every device reads. */
let accountWrites: Promise<unknown> = Promise.resolve()

export function rememberOnAccount(patch: Partial<Preferences>) {
  // one after another, so two quick picks reach the server in the order they were made
  accountWrites = accountWrites
    .then(() => auth.updateMe({ preferences: patch }))
    .catch((err: unknown) => {
      // The pick stays in this tab; say why it did not reach the account instead of dropping it silently.
      console.warn('model pick not saved on the account', err)
    })
}

export const initialModelByKind: Record<SessionKind, string> = { chat: '', report: '', slides: '', image: '', av: '', sheet: '' }

/** Surfaces that fall back to the chat default (`reconcileDefaults`). */
const CHAT_SURFACES: SessionKind[] = ['chat', 'report', 'slides', 'sheet']

/**
 * Remembered pick if still served, else the surface default, else (chat, report, slides) the chat
 * default; never by price. Then a chat surface takes the first listed model (strict-local last);
 * a picture or av surface only when its default is outside the account's allowlist.
 */
export function reconcileDefaults(
  current: Record<SessionKind, string>,
  available: ModelInfo[],
  instanceDefault = '',
  byKind: Partial<Record<SessionKind, string>> = {},
  account: Partial<Record<SessionKind, string>> = {},
): Record<SessionKind, string> {
  const next = { ...current }
  const remembered = accountPicks(account)
  for (const kind of Object.keys(next) as SessionKind[]) {
    const kept = remembered[kind]
    if (kept && available.some((m) => m.id === kept && m.kinds.includes(kind))) {
      next[kind] = kept
      continue
    }
    // no pick of the account's own: the surface follows the admin's default, not a model left over
    const usable = available
      .filter((m) => m.kinds.includes(kind))
      // Catalogue order; a strict-local model only when nothing else serves the surface.
      .sort((a, b) => Number(a.strictLocal ?? false) - Number(b.strictLocal ?? false))
    const chatSurface = CHAT_SURFACES.includes(kind)
    const preferred =
      usable.find((m) => m.id === byKind[kind]) ??
      (chatSurface ? usable.find((m) => m.id === instanceDefault) : undefined)
    if (preferred) next[kind] = preferred.id
    else if (usable.length && (chatSurface || byKind[kind])) next[kind] = usable[0].id
    else next[kind] = ''
  }
  return next
}

/** Composer hand-off key: the conversation id, or `new:<kind>` before it exists. */
export function composerKey(sessionId: string | null, kind: SessionKind): string {
  return sessionId ?? `new:${kind}`
}

export function effectiveModelId(
  session: Pick<Session, 'kind' | 'model' | 'agentId'> | undefined,
  kind: SessionKind,
  agents: Agent[],
  modelByKind: Record<SessionKind, string>,
): string {
  // A picture or clip made in another kind of conversation runs on the person's own pick for it.
  if (session && (kind === 'image' || kind === 'av') && session.kind !== kind) return modelByKind[kind]
  if (session?.model) return session.model
  const agent = session?.agentId ? agents.find((a) => a.id === session.agentId) : undefined
  return agent?.model || modelByKind[kind]
}

/** The reasoning chip a turn of this conversation is sent with. */
export function turnReasoning(get: StoreGet, sessionId: string): ReasoningMode {
  return get().sessions.find((c) => c.id === sessionId)?.reasoningMode ?? 'auto'
}

/** The model a media turn is sent with, honouring the conversation's own pick. */
export function pickedModel(
  s: Pick<State, 'sessions' | 'agents' | 'modelByKind'>,
  sessionId: string,
  kind: SessionKind,
): string | undefined {
  const session = s.sessions.find((c) => c.id === sessionId)
  return effectiveModelId(session, kind, s.agents, s.modelByKind) || undefined
}
