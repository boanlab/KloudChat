import {
  ApiError,
  UnauthorizedError,
  auth,
  authConfig,
  keysApi,
  setAccessToken,
  usageApi,
} from '@/lib/api'
import { applyBrand } from '@/lib/brand'
import { DEFAULT_PASSWORD_MIN } from '@/lib/formCheck'
import { leaveOnSignOut } from '@/lib/push'
import { setMaxUploadMb, setMediaUpload } from '@/lib/uploadLimit'
import type { SessionKind } from '@/types'
import { flushHeldDeletes } from '@/store/deletes'
import { loads } from '@/store/loads'
import {
  announce,
  armIdleWatch,
  clearAccount,
  configureAndWatch,
  disarmIdleWatch,
  endSession,
  forgetDrafts,
  hadSession,
  idleSignOut,
  knownSignedOut,
  refusedRefresh,
  rememberSignedOut,
  renewSession,
  retryRefreshLater,
  scheduleRefresh,
  takeAccount,
  takeGoogleOutcome,
} from '@/store/signIn'
import { tr } from '@/store/state'
import type { State, StoreGet, StoreSet } from '@/store/state'

/** Collapses concurrent refreshes: presenting the refresh cookie twice reads as token reuse. */
let inFlight: Promise<void> | null = null

export const accountSlice = (set: StoreSet, get: StoreGet) => ({
  user: null,
  accountEpoch: 0,
  authenticated: false,
  authLoading: true,
  authError: null,
  authRetryAfter: null,
  signedOutReason: null,
  idleTimeoutMinutes: 0,
  dictationEnabled: false,
  bootstrap: async () => {
    if (inFlight) return inFlight
    inFlight = (async () => {
      const google = takeGoogleOutcome()
      // The cookie just arrived with the page.
      if (google === 'ok') rememberSignedOut(false)
      else if (google) set({ googleOutcome: google })
      // No cookie after a sign-out or failed refresh: asking only logs a 401.
      if (knownSignedOut()) {
        // Signed out by an expiry (not by choice): the reload still says why.
        set({ authenticated: false, user: null, authLoading: false,
          ...(hadSession() ? { signedOutReason: 'expired' as const } : {}) })
        return
      }
      try {
        const session = await auth.refresh()
        // No refresh cookie: signed out, said with 204 rather than a logged 401.
        if (!session) throw new Error('signed_out')
        rememberSignedOut(false)
        takeAccount(set, session.user.id)
        setAccessToken(session.accessToken, session.expiresIn)
        if (!get().authenticated) set({ agreementsDue: session.agreementsDue ?? [] })
        set({ authenticated: true, user: session.user, authLoading: false, authError: null })
        void authConfig
          .get()
          .then((c) => {
            applyBrand(c.brand)
            setMaxUploadMb(c.upload?.maxMb)
            setMediaUpload(c.upload)
            set({
              brand: c.brand,
              legal: c.legal ?? [],
              enabledKinds: (c.enabledKinds ?? ['chat']) as SessionKind[],
              idleTimeoutMinutes: c.idleTimeoutMinutes ?? 0,
              dictationEnabled: Boolean(c.dictationEnabled),
              passwordMinLength: c.password?.minLength ?? DEFAULT_PASSWORD_MIN,
            })
            armIdleWatch(c.idleTimeoutMinutes ?? 0, () => void idleSignOut(get))
          })
          .catch(() => {})
        scheduleRefresh(session.expiresIn, () => void renewSession(set, get))
        // Address-opened conversation first, before the workspace requests take the connections.
        const opened = window.location.pathname.match(/^\/s\/([^/]+)/)?.[1]
        if (opened && session.user.status === 'active' &&
            !get().sessions.some((row) => row.id === opened && row.messages.length > 0)) {
          void get().openSession(opened)
        }
        void get().loadModels()
        void get().loadSessions()
        void get().loadWorkspace()
      } catch (err) {
        // Sign out only on an explicit refusal; a network error or 5xx says nothing about the cookie.
        if (refusedRefresh(err)) {
          // A cookie gone from a browser that was signed in (a reload after the expiry) is an expiry too.
          endSession(set, get().authenticated || hadSession())
        } else if (get().authenticated) {
          retryRefreshLater(() => void get().bootstrap())
        } else {
          disarmIdleWatch()
          setAccessToken(null)
          set({ authenticated: false, user: null, authLoading: false })
          retryRefreshLater(() => void get().bootstrap())
        }
      }
    })().finally(() => {
      inFlight = null
    })
    return inFlight
  },
  login: async (email, password) => {
    set((state) => ({ authError: null, authRetryAfter: null, accountEpoch: state.accountEpoch + 1,
      messageEdit: null, messageEditBusy: false }))
    try {
      const session = await auth.login(email, password)
      rememberSignedOut(false)
      takeAccount(set, session.user.id)
      setAccessToken(session.accessToken, session.expiresIn)
      set({ authenticated: true, user: session.user, authLoading: false, signedOutReason: null,
        agreementsDue: session.agreementsDue ?? [] })
      scheduleRefresh(session.expiresIn, () => void renewSession(set, get))
      announce({ type: 'signed-in', userId: session.user.id })
      // Enabled kinds and the idle limit of this workspace, not the signed-out defaults.
      configureAndWatch(get)
      // `/models`, `/sessions` and the workspace are gated on `active`.
      if (session.user.status === 'active') {
        void get().loadModels()
        void get().loadSessions()
        void get().loadWorkspace()
      }
    } catch (err) {
      set({ authError: err instanceof ApiError ? err.detail : 'network_error',
        authRetryAfter: err instanceof ApiError ? err.retryAfter ?? null : null })
      throw err
    }
  },
  /** Session handed over by a mailed signup-verification link. */
  adoptSession: (session) => {
    // Signed in now: the next load asks for the refresh cookie the server just set.
    rememberSignedOut(false)
    takeAccount(set, session.user.id)
    setAccessToken(session.accessToken, session.expiresIn)
    set((state) => ({ authenticated: true, user: session.user, authLoading: false, authError: null,
      agreementsDue: session.agreementsDue ?? [],
      accountEpoch: state.accountEpoch + 1, messageEdit: null, messageEditBusy: false }))
    scheduleRefresh(session.expiresIn, () => void renewSession(set, get))
    announce({ type: 'signed-in', userId: session.user.id })
    configureAndWatch(get)
    void get().loadModels()
  },
  signup: async (email, password, name, agreed) => {
    set({ authError: null })
    try {
      const { user, session } = await auth.signup(email, password, name, agreed)
      if (session) {
        // `open` signup mode, or the bootstrap admin. The flag a sign-out left would keep the
        // next load from asking for the refresh cookie signup just set.
        rememberSignedOut(false)
        takeAccount(set, session.user.id)
        setAccessToken(session.accessToken, session.expiresIn)
        set({ authenticated: true, user: session.user, authLoading: false, agreementsDue: session.agreementsDue ?? [] })
        scheduleRefresh(session.expiresIn, () => void renewSession(set, get))
        announce({ type: 'signed-in', userId: session.user.id })
        configureAndWatch(get)
        void get().loadModels()
      } else {
        // Pending: log in so the waiting screen has an identity to show.
        await get().login(email, password)
        set({ user })
      }
    } catch (err) {
      set({ authError: err instanceof ApiError ? err.detail : 'network_error' })
      throw err
    }
  },
  logout: async (reason) => {
    forgetDrafts(set, get)
    await flushHeldDeletes()
    // signing out by hand leaves push on this browser; an idle sign-out keeps it (jobs still finish)
    if (!reason) await leaveOnSignOut().catch(() => undefined)
    try {
      await auth.logout()
    } catch {
      // Already gone server-side; the local teardown is what matters.
    }
    clearAccount(set, reason)
    announce({ type: 'signed-out', reason })
  },
  refreshMe: async () => {
    try {
      const before = get().user?.status
      const user = await auth.me()
      set({ user })
      // The approval-waiting screen polls this; the screen it advances to needs a workspace.
      if (before !== 'active' && user.status === 'active') {
        void get().loadModels()
        void get().loadSessions()
        void get().loadWorkspace()
      }
    } catch (err) {
      if (err instanceof UnauthorizedError) await get().bootstrap()
    }
  },
  updateProfile: async (patch) => {
    set({ user: await auth.updateMe(patch) })
  },
  changePassword: async (currentPassword, newPassword) => {
    await auth.changePassword(currentPassword, newPassword)
    const user = get().user
    if (!user?.mustChangePassword) return
    // The old access token ended with the password, and nothing could load before.
    await renewSession(set, get)
    set({ user: { ...user, mustChangePassword: false } })
    void get().loadModels()
    void get().loadSessions()
    void get().loadWorkspace()
  },
  usage: null,
  loadUsage: async (days = 7, range) => {
    const asked = ++loads.usageAsked
    const report = await usageApi.report(days, range).catch(() => null)
    // a slower answer for an earlier period never replaces the one asked last
    if (asked !== loads.usageAsked) return
    if (report) set({ usage: report })
    else set({ notice: tr('사용량을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.') })
  },
  apiKeys: null,
  loadApiKeys: async () => {
    // Throws: the 키 screen shows the failure with 다시 시도 instead of loading forever.
    set({ apiKeys: await keysApi.list() })
  },
  createApiKey: async (name) => {
    const row = await keysApi.create(name)
    set((s) => ({ apiKeys: [{ ...row, secret: null }, ...(s.apiKeys ?? [])] }))
    // The secret is returned once and never stored.
    return row.secret ?? null
  },
  revokeApiKey: async (id) => {
    await keysApi.revoke(id)
    set((s) => ({ apiKeys: (s.apiKeys ?? []).filter((k) => k.id !== id) }))
  },
  brand: { name: 'KloudChat', logo: '' },
  googleOutcome: null,
  legal: [],
  agreementsDue: [],
  agree: async (agreed) => {
    const { user, agreementsDue } = await auth.agree(agreed)
    set({ user, agreementsDue })
  },
  refreshConfig: async () => {
    const c = await authConfig.get().catch(() => null)
    if (!c) return
    applyBrand(c.brand)
    setMaxUploadMb(c.upload?.maxMb)
    setMediaUpload(c.upload)
    set({
      brand: c.brand,
      legal: c.legal ?? [],
      enabledKinds: (c.enabledKinds ?? ['chat']) as SessionKind[],
      idleTimeoutMinutes: c.idleTimeoutMinutes ?? 0,
      dictationEnabled: Boolean(c.dictationEnabled),
      passwordMinLength: c.password?.minLength ?? DEFAULT_PASSWORD_MIN,
      strictLocalWebSearch: c.privacy?.strictLocalWebSearch ?? 'ask',
      internalDataStrictLocal: Boolean(c.privacy?.internalDataStrictLocal),
    })
  },
  strictLocalWebSearch: 'ask',
  internalDataStrictLocal: false,
  passwordMinLength: DEFAULT_PASSWORD_MIN,
  enabledKinds: ['chat', 'report', 'slides'],
}) satisfies Partial<State>
