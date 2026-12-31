/** Keeping, ending and sharing a sign-in: refresh, idle limit, other tabs. */
import { ApiError, auth, setAccessToken, tokenStale } from '@/lib/api'
import { purgeStoredDrafts } from '@/lib/drafts'
import { saveOpenOffice } from '@/lib/officeGuard'
import { purgeUnsent } from '@/lib/unsentSessions'
import { createdWith, unsentPatches } from '@/store/conversations'
import { flushHeldDeletes } from '@/store/deletes'
import { goneRows, loads, touchWorkspace } from '@/store/loads'
import type { AuthSignal, State, StoreGet, StoreSet } from '@/store/state'

/** Silent refresh timer; the access token is memory-only and short-lived. */
let refreshTimer: ReturnType<typeof setTimeout> | null = null

/** Waits after a refresh the network or server dropped: 2 s, 5 s, 15 s, then every 30 s. */
const RENEW_BACKOFF_S = [2, 5, 15, 30]

let renewFailures = 0

/** The retry waiting on the backoff, run early when the browser comes back online. */
let pendingRenewal: (() => void) | null = null

export function scheduleRefresh(expiresIn: number, run: () => void) {
  cancelRefresh()
  // 60s of headroom, and never busier than once a minute.
  const delayMs = Math.max(30, expiresIn - 60) * 1000
  refreshTimer = setTimeout(run, delayMs)
}

export function retryRefreshLater(run: () => void) {
  if (refreshTimer) clearTimeout(refreshTimer)
  const delay = RENEW_BACKOFF_S[Math.min(renewFailures, RENEW_BACKOFF_S.length - 1)]
  renewFailures += 1
  pendingRenewal = run
  refreshTimer = setTimeout(() => {
    pendingRenewal = null
    run()
  }, delay * 1000)
}

function cancelRefresh() {
  if (refreshTimer) clearTimeout(refreshTimer)
  refreshTimer = null
  renewFailures = 0
  pendingRenewal = null
}

/** The server refused the refresh cookie, or there is none; a dropped or 5xx call is not that. */
export function refusedRefresh(err: unknown): boolean {
  return (err instanceof Error && err.message === 'signed_out') ||
    (err instanceof ApiError && (err.status === 401 || err.status === 403))
}

// Idle sign-out, else the silent refresh keeps a session alive forever; pointerdown/keydown/scroll count, mousemove does not.
let idleTimer: ReturnType<typeof setTimeout> | null = null

let idleTeardown: (() => void) | null = null

/** Counts as activity for the idle sign-out: set while the watch is armed. */
let idleRestart: (() => void) | null = null

/** Reports activity the window listeners cannot see (e.g. typing in the HWP editor iframe) to the idle timer. */
export function noteActivity() {
  idleRestart?.()
}

export function armIdleWatch(minutes: number, onIdle: () => void) {
  disarmIdleWatch()
  if (minutes <= 0) return
  const limitMs = minutes * 60_000
  let lastSeen = Date.now()

  const fire = () => {
    disarmIdleWatch()
    onIdle()
  }
  const restart = () => {
    lastSeen = Date.now()
    if (idleTimer) clearTimeout(idleTimer)
    idleTimer = setTimeout(fire, limitMs)
  }
  const onWake = () => {
    // Timers do not run while suspended; measure elapsed time on return.
    if (Date.now() - lastSeen >= limitMs) fire()
    else restart()
  }

  const events = ['pointerdown', 'keydown', 'scroll'] as const
  for (const name of events) window.addEventListener(name, restart, { passive: true })
  document.addEventListener('visibilitychange', onWake)
  window.addEventListener('focus', onWake)
  idleRestart = restart
  restart()

  idleTeardown = () => {
    idleRestart = null
    for (const name of events) window.removeEventListener(name, restart)
    document.removeEventListener('visibilitychange', onWake)
    window.removeEventListener('focus', onWake)
  }
}

/** Idle sign-out; unsaved office-document edits are saved as a version first, with a timeout so a hung save cannot hold the session. */
export async function idleSignOut(get: () => State) {
  await Promise.race([saveOpenOffice(), new Promise((resolve) => setTimeout(resolve, 15_000))])
  await get().logout('idle')
}

/** The workspace's settings after a sign-in, and its idle limit. */
export function configureAndWatch(get: () => State) {
  void get().refreshConfig().then(() => {
    if (get().authenticated) armIdleWatch(get().idleTimeoutMinutes, () => void idleSignOut(get))
  })
}

export function disarmIdleWatch() {
  if (idleTimer) clearTimeout(idleTimer)
  idleTimer = null
  idleTeardown?.()
  idleTeardown = null
}

const SIGNED_OUT_KEY = 'kchat-signed-out'

/** Whether this browser last left the app signed out; storage may be unavailable. */
export function knownSignedOut(): boolean {
  try {
    return localStorage.getItem(SIGNED_OUT_KEY) === '1'
  } catch {
    return false
  }
}

/** Set while this browser holds a sign-in; its loss without a sign-out is an expiry, not a first visit. */
const HAD_SESSION_KEY = 'kchat-had-session'

export function hadSession(): boolean {
  try {
    return localStorage.getItem(HAD_SESSION_KEY) === '1'
  } catch {
    return false
  }
}

function markSession(has: boolean) {
  try {
    if (has) localStorage.setItem(HAD_SESSION_KEY, '1')
    else localStorage.removeItem(HAD_SESSION_KEY)
  } catch {
    // No storage: a reload after an expiry shows the plain sign-in screen.
  }
}

/** `?google=` left by the way back from Google; taken off the address once read. */
export function takeGoogleOutcome(): string | null {
  const url = new URL(window.location.href)
  const outcome = url.searchParams.get('google')
  if (outcome === null) return null
  url.searchParams.delete('google')
  window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash)
  return outcome
}

export function rememberSignedOut(out: boolean) {
  if (!out) markSession(true)
  try {
    if (out) localStorage.setItem(SIGNED_OUT_KEY, '1')
    else localStorage.removeItem(SIGNED_OUT_KEY)
  } catch {
    // No storage: the next load simply asks the server.
  }
}

/** The refresh cookie was refused: signed out here, unsent work kept for the same person. */
export function endSession(set: StoreSet, expired = false) {
  cancelRefresh()
  disarmIdleWatch()
  setAccessToken(null)
  rememberSignedOut(true)
  // A session that ended under a signed-in tab says why on the sign-in screen.
  set({ authenticated: false, user: null, authLoading: false, ...(expired ? { signedOutReason: 'expired' as const } : {}) })
}

/** First half of signing out: half-typed questions must not outlive the account on a shared PC. */
export function forgetDrafts(set: StoreSet, get: StoreGet) {
  purgeStoredDrafts(get().user?.id)
  purgeUnsent(get().user?.id)
  set((state) => ({ accountEpoch: state.accountEpoch + 1,
    messageEdit: null, messageEditBusy: false, composerRestore: null,
    pendingAttachment: null, pendingAttachmentTo: null, draft: '', draftTo: null }))
}

/** Second half of signing out: no token, no timers, and nothing of the account left on screen. */
export function clearAccount(set: StoreSet, reason?: 'idle') {
  // While the token is still held: a delete inside its undo window goes out now.
  void flushHeldDeletes()
  cancelRefresh()
  disarmIdleWatch()
  setAccessToken(null)
  rememberSignedOut(true)
  markSession(false)
  dropAccountData(set)
  set({ authenticated: false, user: null, authError: null, signedOutReason: reason ?? null })
}

/** The account whose work is held here; kept through an expiry, so the same person finds it again. */
let dataOwner: string | null = null

/** A sign-in: work held for another account goes before the new one sees the screen. */
export function takeAccount(set: StoreSet, userId: string) {
  if (dataOwner && dataOwner !== userId) {
    set((state) => ({ accountEpoch: state.accountEpoch + 1 }))
    dropAccountData(set)
  }
  dataOwner = userId
}

/** Never leave one account's work on screen for the next. */
function dropAccountData(set: StoreSet) {
  dataOwner = null
  // Invalidates any workspace or artifact load still in flight for the previous account.
  touchWorkspace()
  loads.artifactsEpoch += 1
  loads.artifactsInFlight = null
  goneRows.clear()
  unsentPatches.clear()
  createdWith.clear()
  set({
    activeSessionId: null,
    openArtifactId: null,
    goneSessions: {},
    pendingDelete: null,
    toast: null,
    notice: null,
    mediaError: null,
    messageEdit: null,
    messageEditBusy: false,
    composerRestore: null,
    pendingAttachment: null,
    pendingAttachmentTo: null,
    draft: '',
    draftTo: null,
    usage: null,
    apiKeys: null,
    governance: null,
    outputPick: { report: null, slides: null },
    reasoningPick: {},
    sessions: [],
    users: [],
    usersPage: null,
    usersQuery: null,
    projects: [],
    artifacts: [],
    skills: [],
    skillStore: [],
    skillStoreLoaded: false,
    designTemplates: [],
    availableTools: [],
    memories: [],
    agents: [],
    connectors: [],
    connectorStore: [],
  })
}

const AUTH_SIGNAL_KEY = 'kchat-auth-signal'

const authChannel =
  typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel('kchat-auth')

export function announce(signal: AuthSignal) {
  if (authChannel) {
    authChannel.postMessage(signal)
    return
  }
  try {
    // `at` makes every signal a change, so the `storage` event fires for a repeat too.
    localStorage.setItem(AUTH_SIGNAL_KEY, JSON.stringify({ ...signal, at: Date.now() }))
  } catch {
    // No storage: other tabs find out at their next refresh.
  }
}

/** Collapses renewals: every request that met a lapsed token waits on the same one. */
let renewing: Promise<boolean> | null = null

/** Renews the access token mid-session; true when a fresh one is in hand. */
export function renewSession(set: StoreSet, get: StoreGet): Promise<boolean> {
  if (!get().authenticated) return Promise.resolve(false)
  renewing ??= (async () => {
    try {
      const session = await auth.refresh()
      if (!session) throw new Error('signed_out')
      if (session.user.id !== get().user?.id) {
        // The cookie now belongs to another account, signed in from another tab.
        forgetDrafts(set, get)
        clearAccount(set)
        rememberSignedOut(false)
        void get().bootstrap()
        return false
      }
      setAccessToken(session.accessToken, session.expiresIn)
      set({ user: session.user })
      scheduleRefresh(session.expiresIn, () => void renewSession(set, get))
      return true
    } catch (err) {
      if (refusedRefresh(err)) endSession(set, true)
      else retryRefreshLater(() => void renewSession(set, get))
      return false
    } finally {
      renewing = null
    }
  })()
  return renewing
}

/** What another tab said about signing in or out. */
function heard(set: StoreSet, get: StoreGet, signal: AuthSignal) {
  if (signal.type === 'signed-out') {
    if (!get().authenticated) return
    forgetDrafts(set, get)
    clearAccount(set, signal.reason)
    return
  }
  if (get().authenticated && signal.userId === get().user?.id) return
  if (get().authenticated) {
    forgetDrafts(set, get)
    clearAccount(set)
  }
  rememberSignedOut(false)
  void get().bootstrap()
}

/** Hears the other tabs, and renews on return to this one. */
export function watchSignIn(set: StoreSet, get: StoreGet) {
  if (authChannel) {
    authChannel.onmessage = (event: MessageEvent<AuthSignal>) => heard(set, get, event.data)
  } else {
    window.addEventListener('storage', (event) => {
      if (event.key !== AUTH_SIGNAL_KEY || !event.newValue) return
      try {
        heard(set, get, JSON.parse(event.newValue) as AuthSignal)
      } catch {
        // Not a signal this build wrote.
      }
    })
  }
  // Timers sleep in a background tab or a closed laptop: renew on return, before the first request.
  const wake = () => {
    if (document.visibilityState !== 'visible') return
    if (!get().authenticated || pendingRenewal) return
    if (tokenStale(60_000)) void renewSession(set, get)
  }
  document.addEventListener('visibilitychange', wake)
  window.addEventListener('focus', wake)
  // Back online: the refresh waiting on its backoff goes now.
  window.addEventListener('online', () => {
    const run = pendingRenewal
    if (!run) return wake()
    if (refreshTimer) clearTimeout(refreshTimer)
    pendingRenewal = null
    run()
  })
}
