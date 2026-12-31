/** What the store holds and does, and the types its parts share. */
import type {
  ApiKeyRow,
  AuthSession,
  ConnectorPatch,
  DesignTemplateRow,
  FileRow,
  FormKind,
  FormRole,
  GovernancePolicy,
  StoreEntry,
  UploadProgress,
  UsageReport,
  WebSearchSetting,
} from '@/lib/api'
import { currentLang, translator } from '@/lib/i18n'
import type { Lang } from '@/lib/i18n'
import type { ImageEditSource } from '@/lib/imageEdit'
import type { AgreementDue, LegalKind, LegalLink } from '@/lib/legal'
import type {
  Agent,
  Artifact,
  Connector,
  MediaTurn,
  MemoryEntry,
  ModelInfo,
  Preferences,
  PrivacyAction,
  Project,
  ReasoningMode,
  ReportOutput,
  SearchConsentAnswer,
  SearchConsentMode,
  Session,
  SessionKind,
  Skill,
  SlidesOutput,
  StoreSkill,
  ToolCatalogEntry,
  TurnOutput,
  User,
  UserListQuery,
  UserPage,
  UserRole,
} from '@/types'

/** Store-side translation (no hooks here); only strings that reach the screen. */
export const tr = translator(currentLang)

export type Theme = 'light' | 'dark' | 'system'

export type SidebarMode = 'full' | 'rail' | 'hidden'

export type UnsentPatch = { title?: string; pinned?: boolean; renderTemplateId?: string; skillIds?: string[] }
  & Partial<Pick<Session, 'model' | 'localOnly' | 'projectId'>> & { reasoningMode?: ReasoningMode }

export type SendOptions = {
  projectId?: string | null
  webSearch?: WebSearchSetting
  /** Ids of already-uploaded files. */
  attachments?: string[]
  /** Their names, for the optimistic bubble. */
  attachmentNames?: string[]
  /** The role picked on an attachment's chip: 양식 (`form`) or 자료 (`material`). */
  attachmentRoles?: Record<string, FormRole>
  /** Output kinds whose saved (project or agent) 양식 is taken off in this conversation. */
  savedFormsOff?: FormKind[]
  /** Skills selected for this turn only. */
  activatedSkillIds?: string[]
  /** Sent with the turn (the session may not exist yet); the server makes it sticky. */
  renderTemplateId?: string
  privacyAction?: PrivacyAction
  privacyDecisionToken?: string
  privacyModelId?: string
  /** Write the pending outline instead of planning again (이대로 생성). */
  approve?: boolean
  /** The figure card's answer; absent means it was not asked. */
  includeFigures?: boolean
  /** A report's file, or PowerPoint for a deck, picked on the screen. */
  outputFormat?: TurnOutput
  /** The outline as edited on the proposal card. */
  plan?: Record<string, unknown>
  /** Answers to a stopped turn's questions, keyed by question id. */
  answers?: Record<string, string>
  /** Chat only: rerun this failed user message in place instead of appending. */
  retryOf?: string
  /** The answer to the search card under `retryOf`'s question (any surface). */
  searchConsent?: SearchConsentAnswer
  /** One-turn model override (다른 모델로 다시 생성). */
  model?: string
  /** Called as soon as a session id exists, before the stream finishes. */
  onSession?: (id: string) => void
  /** Edited forks must reconcile an unaccepted request before allowing a retry. */
  reconcileBeforeRetry?: boolean
}

export interface State {
  // ── auth ──────────────────────────────────────────────────────────────
  user: User | null
  /** Invalidates asynchronous work and in-memory drafts across account changes. */
  accountEpoch: number
  authenticated: boolean
  /** True until the boot-time session check finishes. */
  authLoading: boolean
  /** Backend `detail` code from the last failed auth call. */
  authError: string | null
  /** Seconds left on a sign-in lockout (`Retry-After`), when the server said. */
  authRetryAfter: number | null
  /** Set when the session ended by idle timeout rather than 로그아웃. */
  signedOutReason: 'idle' | 'expired' | null
  /** Minutes of inactivity allowed; 0 is off. */
  idleTimeoutMinutes: number
  /** Whether a speech-to-text backend is configured. */
  dictationEnabled: boolean
  /** The admin's web search in strict-local turns: ask first, queries only, or never. */
  strictLocalWebSearch: SearchConsentMode
  /** The admin keeps internal material (attachments, uploaded pictures) on strict-local models. */
  internalDataStrictLocal: boolean
  /** 「이미지 수정」: the picture its conversation's composer is about to change. */
  imageEdit: ImageEditSource | null
  setImageEdit: (source: ImageEditSource | null) => void
  /** Changes `source` as `prompt` says: a new version beside it, the source kept. */
  editImage: (sessionId: string, prompt: string, source: ImageEditSource) => Promise<void>
  bootstrap: () => Promise<void>
  login: (email: string, password: string) => Promise<void>
  signup: (email: string, password: string, name: string, agreed?: Partial<Record<LegalKind, number>>) => Promise<void>
  adoptSession: (session: AuthSession) => void
  logout: (reason?: 'idle') => Promise<void>
  refreshMe: () => Promise<void>
  updateProfile: (patch: {
    name?: string
    avatarColor?: string
    preferences?: Partial<Preferences>
  }) => Promise<void>
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>

  // ── chrome ────────────────────────────────────────────────────────────
  theme: Theme
  toggleTheme: () => void
  lang: Lang
  toggleLang: () => void
  sidebar: SidebarMode
  /** full → rail → hidden → full. On a narrow layout there is no rail. */
  cycleSidebar: () => void

  // ── data ──────────────────────────────────────────────────────────────
  /** 관리자 › 사용자: the page on screen. */
  users: User[]
  sessions: Session[]
  projects: Project[]
  artifacts: Artifact[]
  skills: Skill[]
  /** Shared skills not yet copied into this account; loaded separately from the workspace. */
  skillStore: StoreSkill[]
  skillStoreLoading: boolean
  /** Whether the shared skill list has answered once; until then 탐색 is loading, not empty. */
  skillStoreLoaded: boolean
  /** Server-shipped, read-only. */
  designTemplates: DesignTemplateRow[]
  availableTools: ToolCatalogEntry[]
  memories: MemoryEntry[]
  agents: Agent[]

  // ── models ────────────────────────────────────────────────────────────
  models: ModelInfo[]
  modelsLoading: boolean
  /** The model list has answered at least once (or failed): before that, an empty list means "not yet". */
  modelsSettled: boolean
  /** Per collection: still loading (an empty list alone cannot say). */
  workspaceLoading: boolean
  artifactsLoading: boolean
  /** Per collection: the last refresh failed and the list may be stale. */
  workspaceFailed: boolean
  artifactsFailed: boolean
  /** False when the proxy did not answer. */
  litellmAvailable: boolean
  /** Strict-local picture model the server uses when the person picked none. */
  strictImageDefault: string
  loadModels: () => Promise<void>

  // ── session / generation ──────────────────────────────────────────────
  activeSessionId: string | null
  /** Sessions with a turn in flight, each holding the abort for its own stream. */
  running: Record<string, () => void>
  modelByKind: Record<SessionKind, string>
  /** Saves the account-wide default model for a surface; per-conversation picks use `setSessionModel`. */
  setModel: (kind: SessionKind, id: string) => void
  /** One remembered model per av mode; `modelByKind.av` mirrors the current mode's. */
  /** Changes one conversation's model; the surface default is left alone. */
  setSessionModel: (sessionId: string, modelId: string) => Promise<void>
  /** Auto is stored as a session mode, never as a synthetic model id. */
  /** Keeps the conversation to self-hosted models; off only before its first turn. */
  setSessionLocalOnly: (sessionId: string, localOnly: boolean) => Promise<void>
  setActiveSession: (id: string | null) => void
  /** Titles only, the most recent page; transcripts arrive with `openSession`. */
  loadSessions: () => Promise<void>
  /** The last `loadSessions` failed: the sidebar says so with 다시 시도. */
  sessionsFailed: boolean
  /** Every conversation of one project, merged into the held list. */
  loadProjectSessions: (projectId: string) => Promise<void>
  /** Fetches the transcript; false when it could not be fetched (never throws). */
  openSession: (id: string) => Promise<boolean>
  /** `openSession` without the sharing of a request already in flight. */
  fetchSession: (id: string) => Promise<boolean>
  /** Continues an agent chat on report/slides with the same agent, sending the conversation and its files. */
  handOff: (
    fromSessionId: string,
    kind: 'report' | 'slides',
    text: string,
    opts?: Pick<SendOptions, 'webSearch' | 'onSession' | 'activatedSkillIds' | 'outputFormat' | 'attachmentRoles'> & {
      attachments?: FileRow[]
    },
  ) => Promise<string>
  forkBeforeMessage: (sessionId: string, messageId: string) => Promise<{
    sessionId: string; attachments: FileRow[]; attachmentIdMap: Record<string, string>
  }>
  messageEdit: { sessionId: string; messageId: string } | null
  messageEditBusy: boolean
  setMessageEditBusy: (busy: boolean) => void
  editMessage: (sessionId: string, messageId: string) => void
  clearMessageEdit: () => void
  newSession: (
    kind: SessionKind,
    opts?: {
      projectId?: string | null
      agentId?: string | null
      /** A model picked for this conversation only (the surface's default is left alone). */
      model?: string
    },
  ) => Promise<string>
  /** Creates an unsent conversation on the server (same id); resolves to the id to use. */
  ensureSession: (id: string) => Promise<string>
  send: (
    sessionId: string | null,
    kind: SessionKind,
    text: string,
    opts?: SendOptions,
  ) => Promise<string>
  /** `send` for a button with no text box of its own: a refusal is said, never thrown. */
  sendOrSay: (
    sessionId: string | null,
    kind: SessionKind,
    text: string,
    opts?: SendOptions,
  ) => Promise<string | null>
  /** Answers a strict-local turn's search card by re-asking its question from the stored transcript with the decision. */
  answerSearchConsent: (
    sessionId: string,
    messageId: string,
    answer: Omit<SearchConsentAnswer, 'messageId'>,
  ) => Promise<void>
  stopStreaming: (sessionId: string) => void
  /** 「이 단계부터 다시 실행」: reruns a stored run from one stage; the result is a new version. */
  rerunStage: (
    sessionId: string,
    runId: string,
    stage: { name: string; label: string },
    answers?: Record<string, string>,
  ) => Promise<void>
  renameSession: (id: string, title: string) => Promise<void>
  /** Sets the skills that stay on for a conversation; `[]` switches them all off. */
  setSessionSkills: (id: string, skillIds: string[]) => Promise<void>
  moveSessionToProject: (id: string, projectId: string | null) => Promise<void>
  /** `files`: the files attached or made in it go too; else they stay in the file box. */
  deleteSession: (id: string, opts?: { files?: boolean }) => Promise<void>
  /** Returns how many the server removed. */
  deleteSessions: (payload: {
    ids?: string[]
    all?: boolean
    /** Delete their artifacts too. */
    artifacts?: boolean
    /** Delete the files attached or made in them too. */
    files?: boolean
  }) => Promise<number>
  /** Sends a failed picture or narration prompt again, as a second turn. */
  retryMediaTurn: (sessionId: string, prompt: string, media?: MediaTurn) => Promise<void>
  generateAudio: (
    sessionId: string | null,
    prompt: string,
    opts?: { projectId?: string | null; onSession?: (id: string) => void; startIn?: SessionKind },
  ) => Promise<void>
  generateImages: (
    sessionId: string | null,
    prompt: string,
    opts?: {
      projectId?: string | null
      onSession?: (id: string) => void
      /** Send the prompt as it stands, without planning. */
      raw?: boolean
      /** The kind of conversation started when there is none yet. */
      startIn?: SessionKind
    },
  ) => Promise<void>
  togglePinSession: (id: string) => Promise<void>
  rateMessage: (
    sessionId: string,
    messageId: string,
    rating: 'up' | 'down' | null,
  ) => Promise<void>


  // ── governance (admin) ────────────────────────────────────────────────
  /** Null until fetched. */
  usage: UsageReport | null
  loadUsage: (days?: number, range?: { start: string; end: string }) => Promise<void>
  /** Null until fetched. */
  apiKeys: ApiKeyRow[] | null
  loadApiKeys: () => Promise<void>
  createApiKey: (name: string) => Promise<string | null>
  revokeApiKey: (id: string) => Promise<void>
  governance: GovernancePolicy | null
  loadGovernance: () => Promise<void>
  setGovernance: (patch: Partial<GovernancePolicy>) => Promise<number>

  // ── image / audio-video ───────────────────────────────────────────────
  imageOptions: { aspect: string; style: string; labels: 'auto' | 'ko' | 'en' | 'none' }
  setImageOptions: (patch: Partial<State['imageOptions']>) => void
  /** Text to drop into the composer; never sent on the user's behalf. */
  draft: string
  /** The composer `draft` is for (`composerKey`); null: whichever is mounted. */
  draftTo: string | null
  setDraft: (text: string, to?: string | null) => void
  /** An earlier version asked for from its card: the panel's version history opens on it, once. */
  versionAsk: { artifactId: string; version: number } | null
  /** Opens the panel on `id`, at an earlier `version` when given. */
  openArtifactAt: (id: string, version?: number) => void
  clearVersionAsk: () => void
  /** Form file a picked template carries to the composer. Consumed once. */
  pendingAttachment: FileRow | null
  /** The composer `pendingAttachment` is for (`composerKey`); null: whichever is mounted. */
  pendingAttachmentTo: string | null
  setPendingAttachment: (file: FileRow | null, to?: string | null) => void
  /** Refused turn's draft, keyed by session (the sending composer may be unmounted). */
  composerRestore: {
    sessionId: string | null
    value: string
    attachments: FileRow[]
    activatedSkillIds: string[]
    error: string
    /** The restored text asks for a picture or audio, not an answer. */
    making?: 'image' | 'av'
  } | null
  setComposerRestore: (restore: State['composerRestore']) => void
  /** Shell-level failure sentence for actions with no screen of their own. Cleared by the bar that shows it. */
  notice: string | null
  setNotice: (notice: string | null) => void
  /** A neutral, passing message with at most one action (「제거」); outlives navigation. */
  toast: { text: string; action?: { label: string; run: () => void } } | null
  /** The server's password rule (`/auth/config`), for every form that sets one. */
  passwordMinLength: number
  setToast: (toast: { text: string; action?: { label: string; run: () => void } } | null) => void
  /** The 형식 picked for a report or deck not yet sent (home screen or an empty session);
   *  null lets the request decide. One place, so a remount or a refused send keeps it. */
  outputPick: { report: ReportOutput | null; slides: SlidesOutput | null }
  setOutputPick: (surface: 'report' | 'slides', value: ReportOutput | SlidesOutput | null) => void
  /** The reasoning chip picked before a conversation exists (the home screen), by surface; the
   *  conversation the next send makes takes it, and keeps it from there (`reasoningMode`). */
  reasoningPick: Partial<Record<SessionKind, ReasoningMode>>
  setReasoningPick: (kind: SessionKind, mode: ReasoningMode) => void
  /** A conversation's reasoning chip; kept on the server like its skills. */
  setSessionReasoning: (id: string, mode: ReasoningMode) => Promise<void>
  /** An empty logo draws the default mark. */
  brand: { name: string; logo: string }
  /** Terms to agree to before the app opens; set at sign-in or load, never over open work. */
  agreementsDue: AgreementDue[]
  agree: (agreed: Partial<Record<LegalKind, number>>) => Promise<void>
  /** Why Google sign-in came back without a session (`routers/google_auth`). */
  googleOutcome: string | null
  /** Published terms and notices. */
  legal: LegalLink[]
  /** Re-reads `/auth/config` so an admin's saved change shows without a reload. */
  refreshConfig: () => Promise<void>
  /** Chat is always among them. */
  enabledKinds: SessionKind[]

  avOptions: {
    durationSec: number
    audioKind: 'narration' | 'music'
    /** Narration only. */
    voice: string
  }
  setAvOptions: (patch: Partial<State['avOptions']>) => void

  // ── artifact panel ────────────────────────────────────────────────────
  openArtifactId: string | null
  openArtifact: (id: string | null) => void
  /** A delete waiting out its undo window. */
  pendingDelete: { label: string; undo: () => void } | null
  /** A component's own delete, held for the same undo window: `restore` puts the row back. */
  deleteLater: (held: HeldDelete) => Promise<void>
  /** Conversations gone in this tab: deleted here (the page leaves them) or not on the server (the page says so). */
  goneSessions: Record<string, 'deleted' | 'missing'>
  mediaError: string | null
  clearMediaError: () => void
  /** Replaces the store's copy with the server's, and returns it. */
  refreshArtifact: (id: string) => Promise<Artifact | null>
  /** Opens a web report or deck as its file (한글, PowerPoint); its conversation follows. */
  openWebDocumentAsFile: (id: string) => Promise<Artifact>
  /** The newest saved version of an artifact the panels saved in place; the answer's card reads it. */
  artifactVersions: Record<string, number>
  noteArtifactVersion: (id: string, version: number) => void

  // ── workspace ─────────────────────────────────────────────────────────
  /** One load at a time; a call during a load waits for one more shared load, so its result is newer than the call. */
  loadWorkspace: () => Promise<void>
  /** Reuses a running load, skips one just finished, else loads. */
  ensureWorkspace: () => Promise<void>
  /** The server defaults `emoji` to 📁. */
  createProject: (
    p: Pick<Project, 'name' | 'description' | 'instructions'> & Partial<Pick<Project, 'emoji'>>,
  ) => Promise<string>
  /** False when the server refused: the change is taken back and the shell says why. */
  updateProject: (id: string, patch: Partial<Project>) => Promise<boolean>
  deleteProject: (id: string) => Promise<void>
  /** Bulk delete behind a confirm; no undo window. */
  deleteMany: (
    kind: 'projects' | 'artifacts' | 'skills' | 'agents' | 'connectors',
    ids: string[],
  ) => Promise<number>
  uploadFile: (file: File, opts?: { projectId?: string; sessionId?: string; onProgress?: UploadProgress }) => Promise<FileRow>
  /** A fresher copy of a project file (its scanned pages were read meanwhile). */
  refreshProjectFile: (row: FileRow) => void
  /** A source added outside the upload path (pasted text, a note made a source): listed first. */
  addProjectFile: (projectId: string, row: FileRow) => void
  /** Indexes the project's unindexed documents, then reloads its rows; returns the counts. */
  reindexProject: (projectId: string) => Promise<{ attempted: number; indexed: number }>
  addProjectUrl: (projectId: string, url: string) => Promise<FileRow>
  /** Files picked in Google Picker brought in as this project's material. */
  deleteFile: (id: string) => Promise<void>
  /** Fetches the template list only if it is not already held. */
  ensureDesignTemplates: () => Promise<void>
  /** Page one, for the current filter or the one passed in. */
  loadArtifacts: (filter?: ArtifactFilter) => Promise<void>
  artifactFilter: ArtifactFilter
  /** Per-kind totals for this filter, from a separate count query. */
  artifactCounts: Record<string, number> | null

  // ── MCP connectors ────────────────────────────────────────────────────
  connectors: Connector[]
  connectorStore: StoreEntry[]
  toggleConnector: (id: string) => Promise<void>
  /** Credential values are write-only server-side. Throws when not saved; then nothing is synced. */
  updateConnectorEnv: (id: string, env: Record<string, string>) => Promise<void>
  /** Name, sharing, shared credentials and the like; the saved row replaces the local one. */
  patchConnector: (id: string, patch: ConnectorPatch) => Promise<void>
  toggleConnectorTool: (id: string, tool: string) => Promise<void>
  installConnector: (id: string, env?: Record<string, string>) => Promise<void>
  uninstallConnector: (id: string) => Promise<void>
  syncConnector: (id: string) => Promise<void>
  addCustomConnector: (
    c: Pick<Connector, 'name' | 'transport' | 'endpoint' | 'auth'> & {
      /** Write-only credentials for the server process. */
      env?: Record<string, string>
    },
  ) => Promise<void>

  // ── workspace ─────────────────────────────────────────────────────────
  toggleSkill: (id: string) => Promise<void>
  /** Resolves to the saved row (a new one carries the server's id). */
  upsertSkill: (s: Skill) => Promise<Skill>
  deleteSkill: (id: string) => Promise<void>
  loadSkillStore: () => Promise<void>
  installSkill: (id: string) => Promise<void>
  upsertMemory: (m: MemoryEntry) => Promise<void>
  deleteMemory: (id: string) => Promise<void>
  togglePinMemory: (id: string) => Promise<void>
  /** Resolves to the saved row; a new agent's `process` is saved with it or not at all. */
  upsertAgent: (a: Agent, process?: Record<string, unknown>) => Promise<Agent>
  /** Copies a shared agent and the skills it runs on. */
  installAgent: (a: Agent) => Promise<void>
  deleteAgent: (id: string) => Promise<void>

  // ── admin ─────────────────────────────────────────────────────────────
  usersLoading: boolean
  /** Totals, tab counts and window of the page in `users`. */
  usersPage: Omit<UserPage, 'items'> | null
  /** The query `users` answers; a change to an account reloads it. */
  usersQuery: UserListQuery | null
  /** One page of the list; without a query, the last one again. */
  loadUsers: (query?: UserListQuery) => Promise<void>
  approveUser: (id: string, monthlyCredits?: number) => Promise<void>
  rejectUser: (id: string) => Promise<void>
  suspendUser: (id: string) => Promise<void>
  reinstateUser: (id: string) => Promise<void>
  rotateLitellmKey: (id: string) => Promise<void>
  removeUser: (id: string, purgeFiles?: boolean) => Promise<void>
  /** Empty means the whole catalogue. */
  setUserModels: (id: string, models: string[]) => Promise<void>
  setUserCredits: (id: string, monthlyCredits: number) => Promise<void>
  setUserRole: (id: string, role: UserRole) => Promise<void>
  updateUser: (id: string, patch: { name?: string; email?: string }) => Promise<void>
  resetUserPassword: (id: string, password: string) => Promise<void>
  replaceLitellmKey: (id: string, key: string) => Promise<void>
}

export type ArtifactFilter = { kind?: string; q?: string }

/** Signing in or out in one tab is said to the others, so none keeps a session that ended. */
export type AuthSignal = { type: 'signed-out'; reason?: 'idle' } | { type: 'signed-in'; userId: string }

export type HeldDelete = { label: string; restore: () => void; commit: () => Promise<unknown> }

export type StoreSet = (u: Partial<State> | ((s: State) => Partial<State>)) => void
export type StoreGet = () => State
