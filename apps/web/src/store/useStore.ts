import type { FormKind, FormRole, OpenArtifact, UploadProgress, WebSearchSetting } from '@/lib/api'
import { startingMode } from '@/lib/superAgent'
import { withAccountPicks } from '@/lib/modelPicks'
import { forgetStoredDraft, purgeStoredDrafts } from '@/lib/drafts'
import { findUnsent, forgetUnsent, keepUnsent, purgeUnsent, unsentId } from '@/lib/unsentSessions'
import { create } from 'zustand'
import { applyBrand } from '@/lib/brand'
import {
  errorCode,
  errorMessage,
} from '@/lib/api'
import { servedAspect } from '@/lib/aspects'
import { mediaFailure, refusedBeforeWrite, refusalSentence, streamFailureSentence, withRetryWait } from '@/lib/failures'
import {
  ApiError,
  PrivacyDecisionError,
  StreamStalledError,
  UnauthorizedError,
  adminApi,
  agentsApi,
  artifactsApi,
  authConfig,
  auth,
  connectorsApi,
  designsApi,
  designTemplatesApi,
  keysApi,
  filesApi,
  memoryApi,
  modelsApi,
  projectsApi,
  sessionsApi,
  setAccessToken,
  setSessionRenewer,
  skillsApi,
  streamRerun,
  streamSession,
  tokenStale,
  toolsApi,
  usageApi,
} from '@/lib/api'
import type {
  AgentRow,
  ApiKeyRow,
  AuthSession,
  ArtifactRow,
  GovernancePolicy,
  StoreEntry,
  ConnectorPatch,
  ConnectorRow,
  DesignRow,
  DesignTemplateRow,
  FileRow,
  MemoryRow,
  MessageRow,
  ModelCatalogue,
  ProjectRow,
  SessionRow,
  SkillRow,
  StoreSkillRow,
  UsageReport,
} from '@/lib/api'
import type {
  Agent,
  Artifact,
  PipelineRun,
  PipelineStage,
  Connector,
  MemoryEntry,
  Message,
  ModelInfo,
  MessageAttachment,
  Project,
  ProjectFile,
  PendingPlan,
  ReportOutput,
  SlidesOutput,
  TurnOutput,
  SearchConsentAnswer,
  SearchConsentMode,
  Session,
  Preferences,
  PrivacyAction,
  PrivacyRouting,
  DeckArtifact,
  ReasoningMode,
  ReportArtifact,
  ReportSection,
  SessionKind,
  Skill,
  Step,
  StoreSkill,
  ToolCatalogEntry,
  User,
  UserListQuery,
  UserPage,
  UserRole,
} from '@/types'
import { fileSize, uid } from '@/lib/utils'
import { DEFAULT_PASSWORD_MIN } from '@/lib/formCheck'
import { currentLang, translator, type Lang } from '@/lib/i18n'
import { counters } from '@/lib/usage'
import { setMaxUploadMb, setMediaUpload } from '@/lib/uploadLimit'
import { LeaveCancelled, leaveOffice, officeDirty, saveOpenOffice } from '@/lib/officeGuard'
import { isStrictAction, searchCardOf } from '@/lib/privacy'
import { FIGURE_STYLES, modelDrawsFigure } from '@/lib/figureRoute'
import { imageModelId, type ImageEditSource } from '@/lib/imageEdit'
import { leaveOnSignOut } from '@/lib/push'
import { voiceFor } from '@/lib/voices'

/** Store-side translation (no hooks here); only strings that reach the screen. */
const tr = translator(currentLang)

/** Send options per user message, for an immediate retry; the server persists the durable subset. */
const sentWith = new Map<string, SendOptions>()
/** Answers a rerun is replacing, by question id, until the new answer row takes them. */
const earlierAnswers = new Map<string, NonNullable<Message['superseded']>>()

type Theme = 'light' | 'dark' | 'system'
type SidebarMode = 'full' | 'rail' | 'hidden'


/** A failed HTTP response is not proof that the server stored nothing. */
export class ChatSendRecoveryError extends Error {
  readonly recovery: 'stored' | 'unknown'

  constructor(recovery: 'stored' | 'unknown') {
    super(`chat_send_${recovery}`)
    this.name = 'ChatSendRecoveryError'
    this.recovery = recovery
  }
}

/** Per-session PATCH queue for model/routing changes; a send waits for the latest one. */
const sessionPersistence = new Map<string, Promise<void>>()

type UnsentPatch = { title?: string; pinned?: boolean; renderTemplateId?: string; skillIds?: string[] }
  & Partial<Pick<Session, 'model' | 'routingMode' | 'localOnly' | 'projectId'>> & { reasoningMode?: ReasoningMode }
/** Settings changed on an unsent conversation, applied right after it is created. */
const unsentPatches = new Map<string, UnsentPatch>()
/** An unsent conversation as its first creation request carried it, until the server holds it all. */
const createdWith = new Map<string, Session>()
/** When each conversation's own row last arrived, against `loadSessions` started before it. */
let rowsFetched = 0
const rowFetchedAt = new Map<string, number>()
/** One creation per unsent conversation, however many sends and uploads ask for it. */
const creatingSessions = new Map<string, Promise<string>>()

/** Whether an unsent conversation is being created for a first message or file. */
export const conversationStarting = (id: string): boolean => creatingSessions.has(id)

function queueSessionPersistence(sessionId: string, persist: () => Promise<void>): Promise<void> {
  const previous = sessionPersistence.get(sessionId) ?? Promise.resolve()
  const queued = previous.catch(() => undefined).then(persist)
  sessionPersistence.set(sessionId, queued)
  const cleanup = () => {
    if (sessionPersistence.get(sessionId) === queued) sessionPersistence.delete(sessionId)
  }
  void queued.then(cleanup, cleanup)
  return queued
}

const noop = () => {}

/** An entry the catalogue did not send. */
const NO_SUPER_OFFER = { available: false, reason: 'no_models' as const, estimate: null }

/** Before the catalogue answers: entries not known yet. */
const NO_SUPER_AGENT: NonNullable<ModelCatalogue['superAgent']> = {
  default: { available: false, reason: null, estimate: null },
  strict: { available: false, reason: null, estimate: null },
  pending: true,
}

/** Marks a session as having a turn in flight, with the abort for that turn. */
function beginRun(set: Set, sessionId: string, abort: () => void = noop) {
  set((s) => ({ running: { ...s.running, [sessionId]: abort } }))
}

/** Ends a session's run and reconciles the transcript with the server. */
function endRun(set: Set, sessionId: string) {
  set((s) => {
    if (!(sessionId in s.running)) return {}
    const { [sessionId]: _done, ...rest } = s.running
    return { running: rest }
  })
  void reconcileSession(set, sessionId)
}

/** Stored transcript over the on-screen one: the server decides messages and text; empty fields keep the screen's value. */
async function reconcileSession(set: Set, sessionId: string) {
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

const openingSessions = new Map<string, Promise<boolean>>()

async function waitForSessionPersistence(sessionId: string): Promise<void> {
  // Loop until the awaited promise is still the last one queued for this session.
  while (true) {
    const pending = sessionPersistence.get(sessionId)
    if (!pending) return
    await pending
    if (sessionPersistence.get(sessionId) === pending) return
  }
}

type SendOptions = {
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

/** What the result card asks of the panel it opens. */
interface ArtifactIntent {
  artifactId: string
  /** Changes on every request, so the same request twice is seen twice. */
  nonce: number
  /** The review pane: a report's sources and checks, a deck's review notes. */
  pane?: 'review'
  /** A deck slide by index. */
  slide?: number
  /** An earlier version, previewed from the version history. */
  version?: number
}

interface State {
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
  signup: (email: string, password: string, name: string) => Promise<void>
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
  designs: DesignRow[]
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
  autoRouting: ModelCatalogue['autoRouting']
  /** Super Agent entries; `pending` until the catalogue answers. */
  superAgent: NonNullable<ModelCatalogue['superAgent']>
  /** How a new chat, report, slides or sheet conversation starts (설정 › 시스템 › 모델). */
  defaultRouting: NonNullable<ModelCatalogue['defaultRoutingByKind']>
  loadModels: () => Promise<void>

  // ── session / generation ──────────────────────────────────────────────
  activeSessionId: string | null
  /** Sessions with a turn in flight, each holding the abort for its own stream. */
  running: Record<string, () => void>
  modelByKind: Record<SessionKind, string>
  /** Saves the account-wide default model for a surface; per-conversation picks use `setSessionModel`. */
  setModel: (kind: SessionKind, id: string) => void
  /** Forgets the home-screen pick for a surface: its new conversations start on the admin default. */
  clearModelPick: (kind: SessionKind) => void
  /** Saves a Super Agent entry as the surface's account-wide start. */
  pickSuperEntry: (kind: SessionKind, entry: 'super' | 'super_strict') => void
  /** One remembered model per av mode; `modelByKind.av` mirrors the current mode's. */
  /** Changes one conversation's model; the surface default is left alone. */
  setSessionModel: (sessionId: string, modelId: string) => Promise<void>
  /** Auto is stored as a session mode, never as a synthetic model id. */
  setSessionRoutingMode: (sessionId: string, mode: Session['routingMode']) => Promise<void>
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
      routingMode?: Session['routingMode']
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
  setSessionTemplate: (id: string, templateId: string | null) => Promise<void>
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
  retryMediaTurn: (sessionId: string, prompt: string) => Promise<void>
  generateAudio: (
    sessionId: string | null,
    prompt: string,
    opts?: { projectId?: string | null; onSession?: (id: string) => void },
  ) => Promise<void>
  generateImages: (
    sessionId: string | null,
    prompt: string,
    opts?: {
      projectId?: string | null
      onSession?: (id: string) => void
      /** Send the prompt as it stands, without planning. */
      raw?: boolean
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
  /** Non-optimistic save, throws on failure. */
  saveGovernance: (patch: Partial<GovernancePolicy>) => Promise<number>

  // ── image / audio-video ───────────────────────────────────────────────
  imageOptions: { aspect: string; style: string; labels: 'auto' | 'ko' | 'en' | 'none' }
  setImageOptions: (patch: Partial<State['imageOptions']>) => void
  /** Text to drop into the composer; never sent on the user's behalf. */
  draft: string
  /** The composer `draft` is for (`composerKey`); null: whichever is mounted. */
  draftTo: string | null
  setDraft: (text: string, to?: string | null) => void
  /** Where an opened artifact should land: its review pane, a slide, an earlier version. Read once by the panel. */
  artifactIntent: ArtifactIntent | null
  /** Opens the panel on `id` and hands it `intent`. */
  openArtifactAt: (id: string, intent: Omit<ArtifactIntent, 'artifactId' | 'nonce'>) => void
  clearArtifactIntent: () => void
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
  /** Rendering template picked in the gallery, waiting for the turn that will use it. */
  pendingTemplate: DesignTemplateRow | null
  setPendingTemplate: (template: DesignTemplateRow | null) => void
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
  /** Re-reads `/auth/config` so an admin's saved change shows without a reload. */
  refreshConfig: () => Promise<void>
  /** Chat is always among them. */
  enabledKinds: SessionKind[]
  /** Super Agent is callable as a model on the API. */
  apiSuperAgent: boolean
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
    kind: 'projects' | 'artifacts' | 'skills' | 'agents' | 'designs' | 'connectors',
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
  /** The page after the oldest row on screen. */
  loadMoreArtifacts: () => Promise<void>
  artifactFilter: ArtifactFilter
  artifactsHasMore: boolean
  artifactsLoadingMore: boolean
  /** The last `loadMoreArtifacts` failed: the gallery offers 다시 시도. */
  artifactsMoreFailed: boolean
  /** Per-kind totals for this filter, from a separate count query. */
  artifactCounts: Record<string, number> | null
  deleteArtifact: (id: string) => Promise<void>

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

/** Bumped on every workspace write, so a stale fetch cannot overwrite newer state. */
let workspaceEpoch = 0
/** A change here (or a sign-out): a load in flight is stale, and so is the last one. */
const touchWorkspace = () => {
  workspaceLoadedAt = 0
  return ++workspaceEpoch
}
/** The workspace load running now, and the one queued behind it (`loadWorkspace`). */
let workspaceLoad: Promise<void> | null = null
let workspaceAgain: Promise<void> | null = null
/** When the last workspace load finished (`ensureWorkspace` reuses it this long). */
let workspaceLoadedAt = 0
const WORKSPACE_FRESH_MS = 5_000

/** The usage report asked for last (`loadUsage`). */
let usageAsked = 0

/** Rows deleted here whose requests are still held or on their way: no list brings them back. */
const goneRows = new Set<string>()
const notGone = <T extends { id: string }>(rows: T[]): T[] => rows.filter((row) => !goneRows.has(row.id))

/** Matches the server's page size. */
const ARTIFACT_PAGE = 60
/** Unpinned conversations the sidebar asks for; 모든 대화 보기 pages through the rest. */
const SIDEBAR_SESSIONS = 100

type ArtifactFilter = { kind?: string; q?: string }

/** Which artifact fetch is current; a stale reply must not overwrite a newer one. */
let artifactsEpoch = 0
/** Serialised filter currently being fetched; dedupes same-tick requests. */
let artifactsInFlight: string | null = null

/** Canonical filter shape, so equal filters serialise identically. */
function sameFilter(filter: ArtifactFilter): ArtifactFilter {
  const kind = filter.kind || undefined
  const q = filter.q?.trim() || undefined
  return { ...(kind ? { kind } : {}), ...(q ? { q } : {}) }
}

/** Model picks of the signed-in account, from the server copy (`preferences.modelByKind`); nothing is kept in this browser. */
function accountPicks(
  account: Partial<Record<SessionKind, string>> | undefined,
): Partial<Record<SessionKind, string>> {
  return { ...(account ?? {}) }
}

/** Keeps the picks on the account, the one copy every device reads. */
let accountWrites: Promise<unknown> = Promise.resolve()
function rememberOnAccount(patch: Partial<Preferences>) {
  // one after another, so two quick picks reach the server in the order they were made
  accountWrites = accountWrites
    .then(() => auth.updateMe({ preferences: patch }))
    .catch((err: unknown) => {
      // The pick stays in this tab; say why it did not reach the account instead of dropping it silently.
      console.warn('model pick not saved on the account', err)
    })
}

const initialModelByKind: Record<SessionKind, string> = { chat: '', report: '', slides: '', image: '', av: '', sheet: '' }

// `system` is stored as-is, never the resolved colour, so the OS setting keeps applying.
const darkQuery = window.matchMedia('(prefers-color-scheme: dark)')

const initialTheme: Theme = (localStorage.getItem('kchat-theme') as Theme | null) ?? 'system'

let currentTheme: Theme = initialTheme

function applyTheme(theme: Theme) {
  currentTheme = theme
  const dark = theme === 'system' ? darkQuery.matches : theme === 'dark'
  document.documentElement.classList.toggle('dark', dark)
  localStorage.setItem('kchat-theme', theme)
}
applyTheme(initialTheme)

darkQuery.addEventListener('change', () => {
  if (currentTheme === 'system') applyTheme('system')
})

const initialLang: Lang =
  (localStorage.getItem('kchat-lang') as Lang | null) ??
  (navigator.language?.toLowerCase().startsWith('ko') ? 'ko' : 'en')

function applyLang(lang: Lang) {
  document.documentElement.lang = lang
  localStorage.setItem('kchat-lang', lang)
}
applyLang(initialLang)

/** Silent refresh timer; the access token is memory-only and short-lived. */
let refreshTimer: ReturnType<typeof setTimeout> | null = null

/** Collapses concurrent refreshes: presenting the refresh cookie twice reads as token reuse. */
let inFlight: Promise<void> | null = null

/** Waits after a refresh the network or server dropped: 2 s, 5 s, 15 s, then every 30 s. */
const RENEW_BACKOFF_S = [2, 5, 15, 30]
let renewFailures = 0
/** The retry waiting on the backoff, run early when the browser comes back online. */
let pendingRenewal: (() => void) | null = null

function scheduleRefresh(expiresIn: number, run: () => void) {
  cancelRefresh()
  // 60s of headroom, and never busier than once a minute.
  const delayMs = Math.max(30, expiresIn - 60) * 1000
  refreshTimer = setTimeout(run, delayMs)
}

function retryRefreshLater(run: () => void) {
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
function refusedRefresh(err: unknown): boolean {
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

function armIdleWatch(minutes: number, onIdle: () => void) {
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
async function idleSignOut(get: () => State) {
  await Promise.race([saveOpenOffice(), new Promise((resolve) => setTimeout(resolve, 15_000))])
  await get().logout('idle')
}

/** The workspace's settings after a sign-in, and its idle limit. */
function configureAndWatch(get: () => State) {
  void get().refreshConfig().then(() => {
    if (get().authenticated) armIdleWatch(get().idleTimeoutMinutes, () => void idleSignOut(get))
  })
}

function disarmIdleWatch() {
  if (idleTimer) clearTimeout(idleTimer)
  idleTimer = null
  idleTeardown?.()
  idleTeardown = null
}

/** A prompt sent to a media surface through chat goes back to the composer, where its options live. */
function handToTheComposer(set: Set, text: string) {
  set({ draft: text, draftTo: null })
}

/** Surfaces that fall back to the chat default (`reconcileDefaults`). */
const CHAT_SURFACES: SessionKind[] = ['chat', 'report', 'slides', 'sheet']

/**
 * Remembered pick if still served, else the surface default, else (chat, report, slides) the chat
 * default; never by price. Then a chat surface takes the first listed model (strict-local last);
 * a picture or av surface only when its default is outside the account's allowlist.
 */
function reconcileDefaults(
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
  session: Pick<Session, 'model' | 'agentId'> | undefined,
  kind: SessionKind,
  agents: Agent[],
  modelByKind: Record<SessionKind, string>,
): string {
  if (session?.model) return session.model
  const agent = session?.agentId ? agents.find((a) => a.id === session.agentId) : undefined
  return agent?.model || modelByKind[kind]
}

/** The reasoning chip a turn of this conversation is sent with. */
function turnReasoning(get: Get, sessionId: string): ReasoningMode {
  return get().sessions.find((c) => c.id === sessionId)?.reasoningMode ?? 'auto'
}

/** The mode a new conversation starts in (`startingMode`), from this store's state. */
export function startingRoutingMode(
  s: Pick<State, 'superAgent' | 'user' | 'defaultRouting' | 'agents'>,
  kind: SessionKind,
  agentId?: string | null,
  projectId?: string | null,
): Session['routingMode'] {
  const agent = agentId ? s.agents.find((a) => a.id === agentId) : undefined
  return startingMode({
    kind,
    // an agent not loaded yet is taken to fix its model: the server decides
    agentModel: agentId ? (agent ? agent.model : 'unknown') : null,
    superAgent: s.superAgent,
    homePick: s.user?.preferences.modelByKind?.[kind],
    defaultRouting: s.defaultRouting,
    projectId,
  })
}

/** The model a media turn is sent with, honouring the conversation's own pick. */
function pickedModel(
  s: Pick<State, 'sessions' | 'agents' | 'modelByKind'>,
  sessionId: string,
  kind: SessionKind,
): string | undefined {
  const session = s.sessions.find((c) => c.id === sessionId)
  return effectiveModelId(session, kind, s.agents, s.modelByKind) || undefined
}

const SIGNED_OUT_KEY = 'kchat-signed-out'
/** Whether this browser last left the app signed out; storage may be unavailable. */
function knownSignedOut(): boolean {
  try {
    return localStorage.getItem(SIGNED_OUT_KEY) === '1'
  } catch {
    return false
  }
}
/** Set while this browser holds a sign-in; its loss without a sign-out is an expiry, not a first visit. */
const HAD_SESSION_KEY = 'kchat-had-session'
function hadSession(): boolean {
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
function rememberSignedOut(out: boolean) {
  if (!out) markSession(true)
  try {
    if (out) localStorage.setItem(SIGNED_OUT_KEY, '1')
    else localStorage.removeItem(SIGNED_OUT_KEY)
  } catch {
    // No storage: the next load simply asks the server.
  }
}

/** The refresh cookie was refused: signed out here, unsent work kept for the same person. */
function endSession(set: Set, expired = false) {
  cancelRefresh()
  disarmIdleWatch()
  setAccessToken(null)
  rememberSignedOut(true)
  // A session that ended under a signed-in tab says why on the sign-in screen.
  set({ authenticated: false, user: null, authLoading: false, ...(expired ? { signedOutReason: 'expired' as const } : {}) })
}

/** First half of signing out: half-typed questions must not outlive the account on a shared PC. */
function forgetDrafts(set: Set, get: Get) {
  purgeStoredDrafts(get().user?.id)
  purgeUnsent(get().user?.id)
  set((state) => ({ accountEpoch: state.accountEpoch + 1,
    messageEdit: null, messageEditBusy: false, composerRestore: null,
    pendingAttachment: null, pendingAttachmentTo: null, draft: '', draftTo: null }))
}

/** Second half of signing out: no token, no timers, and nothing of the account left on screen. */
function clearAccount(set: Set, reason?: 'idle') {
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
function takeAccount(set: Set, userId: string) {
  if (dataOwner && dataOwner !== userId) {
    set((state) => ({ accountEpoch: state.accountEpoch + 1 }))
    dropAccountData(set)
  }
  dataOwner = userId
}

/** Never leave one account's work on screen for the next. */
function dropAccountData(set: Set) {
  dataOwner = null
  // Invalidates any workspace or artifact load still in flight for the previous account.
  touchWorkspace()
  artifactsEpoch += 1
  artifactsInFlight = null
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
    designs: [],
    designTemplates: [],
    availableTools: [],
    memories: [],
    agents: [],
    connectors: [],
    connectorStore: [],
  })
}

/** Signing in or out in one tab is said to the others, so none keeps a session that ended. */
type AuthSignal = { type: 'signed-out'; reason?: 'idle' } | { type: 'signed-in'; userId: string }
const AUTH_SIGNAL_KEY = 'kchat-auth-signal'
const authChannel =
  typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel('kchat-auth')

function announce(signal: AuthSignal) {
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

export const useStore = create<State>((set, get) => ({
  user: null,
  accountEpoch: 0,
  pendingDelete: null,
  deleteLater: (held) =>
    holdDelete(set, get, {
      ...held,
      restore: () => {
        held.restore()
        set({ pendingDelete: null })
      },
    }),
  goneSessions: {},
  mediaError: null,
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
        set({ authenticated: true, user: session.user, authLoading: false, authError: null })
        void authConfig
          .get()
          .then((c) => {
            applyBrand(c.brand)
            setMaxUploadMb(c.upload?.maxMb)
            setMediaUpload(c.upload)
            set({
              brand: c.brand,
              enabledKinds: (c.enabledKinds ?? ['chat']) as SessionKind[],
              apiSuperAgent: Boolean(c.apiSuperAgentEnabled),
              idleTimeoutMinutes: c.idleTimeoutMinutes ?? 0,
              dictationEnabled: Boolean(c.dictationEnabled),
              passwordMinLength: c.password?.minLength ?? DEFAULT_PASSWORD_MIN,
            })
            armIdleWatch(c.idleTimeoutMinutes ?? 0, () => void idleSignOut(get))
          })
          .catch(() => {})
        scheduleRefresh(session.expiresIn, () => void renewSession())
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
      set({ authenticated: true, user: session.user, authLoading: false, signedOutReason: null })
      scheduleRefresh(session.expiresIn, () => void renewSession())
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
      accountEpoch: state.accountEpoch + 1, messageEdit: null, messageEditBusy: false }))
    scheduleRefresh(session.expiresIn, () => void renewSession())
    announce({ type: 'signed-in', userId: session.user.id })
    configureAndWatch(get)
    void get().loadModels()
  },

  signup: async (email, password, name) => {
    set({ authError: null })
    try {
      const { user, session } = await auth.signup(email, password, name)
      if (session) {
        // `open` signup mode, or the bootstrap admin. The flag a sign-out left would keep the
        // next load from asking for the refresh cookie signup just set.
        rememberSignedOut(false)
        takeAccount(set, session.user.id)
        setAccessToken(session.accessToken, session.expiresIn)
        set({ authenticated: true, user: session.user, authLoading: false })
        scheduleRefresh(session.expiresIn, () => void renewSession())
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
  },

  theme: initialTheme,
  toggleTheme: () => {
    // 'system' stays until the first click, which picks the opposite of what is on screen
    const theme = get().theme
    const dark = theme === 'system' ? darkQuery.matches : theme === 'dark'
    const next: Theme = dark ? 'light' : 'dark'
    applyTheme(next)
    set({ theme: next })
  },
  lang: initialLang,
  toggleLang: () => {
    const next: Lang = get().lang === 'ko' ? 'en' : 'ko'
    applyLang(next)
    set({ lang: next })
  },
  // Three columns do not fit under ~1024px; start hidden there.
  sidebar: window.matchMedia('(min-width: 1024px)').matches ? 'full' : 'hidden',
  cycleSidebar: () =>
    set((s) => {
      // No rail on a narrow layout.
      const order: SidebarMode[] = window.matchMedia('(min-width: 1024px)').matches
        ? ['full', 'rail', 'hidden']
        : ['full', 'hidden']
      const at = order.indexOf(s.sidebar)
      return { sidebar: order[(at + 1) % order.length] ?? 'full' }
    }),

  users: [],
  usersLoading: false,
  usersPage: null,
  usersQuery: null,
  models: [],
  modelsLoading: false,
  modelsSettled: false,
  workspaceLoading: true,
  artifactsLoading: true,
  artifactsLoadingMore: false,
  artifactsMoreFailed: false,
  sessionsFailed: false,
  artifactsHasMore: false,
  artifactFilter: {},
  artifactCounts: null,
  workspaceFailed: false,
  artifactsFailed: false,
  litellmAvailable: true,
  strictImageDefault: '',
  superAgent: NO_SUPER_AGENT,
  defaultRouting: {},
  autoRouting: {
    enabled: false,
    available: false,
    reason: 'disabled',
    classifierModelId: null,
    economyModelIds: [],
    qualityAvailable: false,
    qualityReason: 'disabled',
    qualityModelIds: [],
  },

  sessions: [],
  projects: [],
  artifacts: [],
  skills: [],
  skillStore: [],
  skillStoreLoading: false,
  skillStoreLoaded: false,
  designs: [],
  designTemplates: [],
  availableTools: [],
  memories: [],
  agents: [],
  connectorStore: [],

  loadWorkspace: () => {
    if (workspaceLoad) {
      // One load in flight at a time; a second request queues behind it.
      workspaceAgain ??= workspaceLoad.then(() => {
        workspaceAgain = null
        return get().loadWorkspace()
      })
      return workspaceAgain
    }
    /** A partial failure still renders the rest. */
    const fetchWorkspace = async () => {
      const epoch = ++workspaceEpoch
      // Artifacts load through their own (deduplicated) action.
      void get().loadArtifacts({})
      // Each list is shown as soon as it arrives, so a slow one holds back no other.
      const fresh = () => epoch === workspaceEpoch
      const each = <T,>(load: Promise<T>, apply: (value: T) => Partial<State>) =>
        load.then((value) => {
          if (fresh()) set(apply(value))
        })
      const results = await Promise.allSettled([
        each(agentsApi.list(), (rows) => ({ agents: notGone(rows).map(toAgent) })),
        each(projectsApi.list(), (rows) => ({ projects: rows.map(shownProject) })),
        each(skillsApi.list(), (rows) => ({ skills: notGone(rows).map(toSkill) })),
        each(designsApi.list(), (rows) => ({ designs: rows })),
        each(designTemplatesApi.list(), (rows) => ({ designTemplates: rows })),
        each(memoryApi.list(), (rows) => ({ memories: notGone(rows).map(toMemory) })),
        each(connectorsApi.list(), (rows) => ({ connectors: rows.map(toConnector) })),
        each(connectorsApi.store(), (rows) => ({ connectorStore: rows })),
        each(toolsApi.list(), (rows) => ({ availableTools: rows })),
      ])
      if (!fresh()) return
      set({
        workspaceLoading: false,
        workspaceFailed: results.some((r) => r.status === 'rejected'),
      })
    }
    workspaceLoad = fetchWorkspace().finally(() => {
      workspaceLoad = null
      workspaceLoadedAt = Date.now()
    })
    return workspaceLoad
  },
  ensureWorkspace: () =>
    workspaceLoad ??
    (Date.now() - workspaceLoadedAt < WORKSPACE_FRESH_MS ? Promise.resolve() : get().loadWorkspace()),

  usage: null,
  loadUsage: async (days = 7, range) => {
    const asked = ++usageAsked
    const report = await usageApi.report(days, range).catch(() => null)
    // a slower answer for an earlier period never replaces the one asked last
    if (asked !== usageAsked) return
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
  governance: null,
  loadGovernance: async () => {
    const policy = await usageApi.governance().catch(() => null)
    if (policy) set({ governance: policy })
  },
  setGovernance: async (patch) => {
    // Optimistic; the reload below is what the screen trusts.
    set((s) => (s.governance ? { governance: { ...s.governance, ...patch } } : s))
    const result = await usageApi.setGovernance(patch).catch((err) => {
      // The reload puts the saved policy back on screen; say the change did not hold.
      get().setToast({ text: errorMessage(err, tr('정책을 저장하지 못했습니다. 이전에 저장된 값을 다시 표시합니다.')) })
      return null
    })
    await get().loadGovernance()
    return result?.clearedMessages ?? 0
  },
  saveGovernance: async (patch) => {
    const result = await usageApi.setGovernance(patch)
    await get().loadGovernance()
    return result.clearedMessages
  },

  loadModels: async () => {
    set({ modelsLoading: true })
    try {
      const {
        models: live,
        litellmAvailable,
        defaultChatModel,
        defaultModelByKind,
        strictImageDefault,
        autoRouting,
        superAgent,
        defaultRoutingByKind,
      } = await modelsApi.list()
      set((s) => ({
        models: live,
        litellmAvailable,
        strictImageDefault: strictImageDefault ?? '',
        superAgent: superAgent
          ? { default: superAgent.default, strict: superAgent.strict, projectStrict: superAgent.projectStrict ?? false }
          : { default: NO_SUPER_OFFER, strict: NO_SUPER_OFFER },
        defaultRouting: defaultRoutingByKind ?? {},
        autoRouting: autoRouting ?? {
          enabled: false,
          available: false,
          reason: 'disabled',
          classifierModelId: null,
          economyModelIds: [],
          qualityAvailable: false,
          qualityReason: 'disabled',
          qualityModelIds: [],
        },
        modelsLoading: false,
        modelsSettled: true,
        modelByKind: reconcileDefaults(
          s.modelByKind,
          live,
          defaultChatModel,
          defaultModelByKind,
          s.user?.preferences.modelByKind,
        ),
      }))
    } catch {
      // Keep what is loaded. `litellmAvailable` describes the list, not this request.
      set((s) => ({
        modelsLoading: false,
        modelsSettled: true,
        litellmAvailable: s.models.length > 0 ? s.litellmAvailable : false,
      }))
    }
  },

  loadUsers: async (query) => {
    const asked = query ?? get().usersQuery
    if (!asked) return
    set({ usersLoading: true, usersQuery: asked })
    try {
      const { items, ...page } = await adminApi.usersPage(asked)
      // A later query has been asked meanwhile: its answer is the one to show.
      if (get().usersQuery !== asked) return
      set({ users: items ?? [], usersPage: page.counts ? page : null, usersLoading: false })
    } catch {
      if (get().usersQuery === asked) set({ usersLoading: false })
    }
  },

  activeSessionId: null,
  running: {},
  modelByKind: initialModelByKind,
  setModel: (kind, id) =>
    set((s) => {
      const next = { ...s.modelByKind, [kind]: id }
      // Only picks are remembered: a surface left on its default keeps following the admin's.
      const picks = { ...accountPicks(s.user?.preferences.modelByKind), [kind]: id }
      // The pick follows the account, so the next browser opens on it too.
      if (s.user) rememberOnAccount({ modelByKind: picks })
      return {
        modelByKind: next,
        ...(s.user
          ? { user: { ...s.user, preferences: { ...s.user.preferences, modelByKind: picks } } }
          : {}),
      }
    }),
  pickSuperEntry: (kind, entry) =>
    set((s) => {
      const picks = { ...accountPicks(s.user?.preferences.modelByKind), [kind]: entry }
      if (s.user) rememberOnAccount({ modelByKind: picks })
      return s.user ? { user: { ...s.user, preferences: { ...s.user.preferences, modelByKind: picks } } } : {}
    }),
  clearModelPick: (kind) =>
    set((s) => {
      const picks = accountPicks(s.user?.preferences.modelByKind)
      if (!(kind in picks)) return {}
      delete picks[kind]
      if (s.user) rememberOnAccount({ modelByKind: picks })
      return s.user ? { user: { ...s.user, preferences: { ...s.user.preferences, modelByKind: picks } } } : {}
    }),
  setSessionModel: async (sessionId, modelId) => {
    if (holdUnsent(set, get, sessionId, { model: modelId, routingMode: 'manual' })) return
    const previous = get().sessions.find((session) => session.id === sessionId)
    set((s) => ({
      sessions: s.sessions.map((c) =>
        c.id === sessionId ? { ...c, model: modelId, routingMode: 'manual' } : c,
      ),
    }))
    try {
      await queueSessionPersistence(sessionId, () =>
        sessionsApi
          .update(sessionId, { model: modelId, routingMode: 'manual' })
          .then(() => undefined),
      )
    } catch {
      const current = get().sessions.find((session) => session.id === sessionId)
      if (previous && current?.model === modelId && current.routingMode === 'manual') {
        set((s) => ({
          sessions: s.sessions.map((session) =>
            session.id === sessionId ? previous : session,
          ),
        }))
      }
      void get().loadSessions()
    }
  },
  setSessionRoutingMode: async (sessionId, mode) => {
    if (holdUnsent(set, get, sessionId, { routingMode: mode })) return
    const previous = get().sessions.find((session) => session.id === sessionId)?.routingMode
    set((s) => ({
      sessions: s.sessions.map((session) =>
        session.id === sessionId ? { ...session, routingMode: mode } : session,
      ),
    }))
    try {
      await queueSessionPersistence(sessionId, () =>
        sessionsApi.update(sessionId, { routingMode: mode }).then(() => undefined),
      )
    } catch (error) {
      const current = get().sessions.find((session) => session.id === sessionId)
      if (previous && current?.routingMode === mode) {
        set((s) => ({
          sessions: s.sessions.map((session) =>
            session.id === sessionId ? { ...session, routingMode: previous } : session,
          ),
        }))
      }
      void get().loadSessions()
      throw error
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
    const asked = rowsFetched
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
    const accountSet: Set = (patch) => { if (ownsAccount()) set(patch) }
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
      rowFetchedAt.set(id, ++rowsFetched)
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
      if (found.length) set((s) => ({ artifacts: [...found, ...s.artifacts] }))
    } catch {
      // The transcript is in; an artifact lookup that broke is not a failed load.
    }
    return true
  },

  newSession: async (
    kind,
    { projectId = null, agentId = null, routingMode, model } = {},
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
      routingMode: routingMode ?? startingRoutingMode(state, kind, agentId, projectId),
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
        model: row.model || null, routingMode: row.routingMode,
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
      rowFetchedAt.set(made.id, ++rowsFetched)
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
    rowFetchedAt.set(fork.id, ++rowsFetched)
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
    const turnKind: SessionKind = kind === 'report' && officeReport(get(), id) ? 'chat' : kind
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

    const turnSet: Set = opts.reconcileBeforeRetry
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

  setSessionTemplate: async (id, templateId) => {
    if (holdUnsent(set, get, id, { renderTemplateId: templateId }, { renderTemplateId: templateId ?? '' })) return
    set((s) => ({
      sessions: s.sessions.map((c) =>
        c.id === id ? { ...c, renderTemplateId: templateId } : c,
      ),
    }))
    // `''` clears it; `null` on the wire reads as "field not mentioned".
    await sessionsApi
      .update(id, { renderTemplateId: templateId ?? '' })
      .catch(() => get().loadSessions())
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
  retryMediaTurn: async (sessionId, prompt) => {
    const kind = get().sessions.find((c) => c.id === sessionId)?.kind
    if (kind === 'image') await get().generateImages(sessionId, prompt)
    else if (kind === 'av') await get().generateAudio(sessionId, prompt)
  },

  generateAudio: async (sessionId, prompt, opts = {}) => {
    const { avOptions } = get()
    const fresh = sessionId ? null : await get().newSession('av', { projectId: opts.projectId ?? null })
    let id: string
    try {
      id = await get().ensureSession(sessionId ?? fresh!)
    } catch (err) {
      if (fresh) void get().deleteSession(fresh)
      set({ mediaError: errorMessage(err, tr('오디오를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
      return
    }
    if (fresh) opts.onSession?.(id)
    const { promptId, answerId } = beginMediaTurn(set, id, prompt)
    beginRun(set, id)
    try {
      const row = await sessionsApi.audio(id, {
        prompt,
        model: pickedModel(get(), id, 'av'),
        audioKind: avOptions.audioKind === 'music' ? 'music' : 'narration',
        voice: voiceFor(
          get().models.find((m) => m.id === pickedModel(get(), id, 'av')),
          avOptions.voice,
        ),
        seconds: avOptions.durationSec,
      })
      set((s) => ({ artifacts: [toArtifact(row), ...s.artifacts] }))
      finishMediaTurn(set, id, answerId, [row.id], false)
      await get().loadSessions()
      // The server's rows carry the message ids and the settled charge.
      await get().openSession(id)
      // The sidebar balance is the account's, not a turn's: re-read it after the charge.
      await get().refreshMe().catch(() => {})
    } catch (err) {
      failMediaTurn(set, id, promptId, answerId, mediaFailure(err, tr('오디오를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.'), tr))
    } finally {
      endRun(set, id)
    }
  },
  generateImages: async (sessionId, prompt, opts = {}) => {
    const { imageOptions, modelByKind } = get()
    const fresh = sessionId ? null : await get().newSession('image', { projectId: opts.projectId ?? null })
    let id: string
    try {
      id = await get().ensureSession(sessionId ?? fresh!)
    } catch (err) {
      if (fresh) void get().deleteSession(fresh)
      set({ mediaError: errorMessage(err, tr('이미지를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
      return
    }
    if (fresh) opts.onSession?.(id)
    const { promptId, answerId } = beginMediaTurn(set, id, prompt)
    beginRun(set, id)
    try {
      // Figure chips go to a language model as a flowchart drawn with the deck-export shapes, unless the picked
      // picture model is an outside one: that model draws the figure itself (the server checks its labels).
      const imageModel = pickedModel(get(), id, 'image')
      const figure =
        opts.raw || modelDrawsFigure(get().models.find((m) => m.id === imageModel))
          ? undefined
          : FIGURE_STYLES[imageOptions.style]
      if (figure) {
        try {
          const rows = [await drawFigure(id, prompt, figure, modelByKind.chat || undefined)]
          set((s) => ({ artifacts: [...rows.map(toArtifact), ...s.artifacts] }))
          finishMediaTurn(set, id, answerId, rows.map((row) => row.id), false)
          await get().loadSessions()
          await get().openSession(id)
        } catch (err) {
          // The drawing step's own sentences are ours to show; server text is not.
          const said =
            err instanceof ApiError
              ? mediaFailure(err, tr('도식을 만들지 못했습니다. 잠시 뒤 다시 시도하세요.'), tr)
              : err instanceof Error && err.message
                ? err.message
                : tr('도식을 만들지 못했습니다. 잠시 뒤 다시 시도하세요.')
          failMediaTurn(set, id, promptId, answerId, said)
        }
        return
      }
      const rows = await sessionsApi.images(id, {
        prompt,
        model: imageModel,
        aspect: servedAspect(
          imageOptions.aspect,
          get().models.find((m) => m.id === imageModel),
        ),
        style: opts.raw ? '없음' : imageOptions.style,
        labels: imageOptions.labels,
        count: 1,
        raw: opts.raw,
      })
      set((s) => ({ artifacts: [...rows.map(toArtifact), ...s.artifacts] }))
      finishMediaTurn(
        set,
        id,
        answerId,
        rows.map((row) => row.id),
        rows.length < 1,
      )
      await get().loadSessions()
      // The server's rows carry the message ids and the settled charge.
      await get().openSession(id)
      await get().refreshMe().catch(() => {})
    } catch (err) {
      failMediaTurn(set, id, promptId, answerId, mediaFailure(err, tr('이미지를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.'), tr))
    } finally {
      endRun(set, id)
    }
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

  imageOptions: { aspect: '16:9', style: '자동', labels: 'auto' },
  setImageOptions: (patch) => set((s) => ({ imageOptions: { ...s.imageOptions, ...patch } })),
  draft: '',
  draftTo: null,
  setDraft: (draft, to = null) => set({ draft, draftTo: to }),
  pendingAttachment: null,
  pendingAttachmentTo: null,
  setPendingAttachment: (pendingAttachment, to = null) => set({ pendingAttachment, pendingAttachmentTo: to }),
  artifactIntent: null,
  openArtifactAt: (id, intent) => {
    set({ artifactIntent: { ...intent, artifactId: id, nonce: Date.now() } })
    get().openArtifact(id)
  },
  clearArtifactIntent: () => set({ artifactIntent: null }),
  composerRestore: null,
  setComposerRestore: (composerRestore) => set({ composerRestore }),
  notice: null,
  setNotice: (notice) => set({ notice }),
  toast: null,
  setToast: (toast) => set({ toast }),
  pendingTemplate: null,
  setPendingTemplate: (pendingTemplate) => set({ pendingTemplate }),
  outputPick: { report: null, slides: null },
  setOutputPick: (surface, value) => set((s) => ({ outputPick: { ...s.outputPick, [surface]: value } })),
  reasoningPick: {},
  setReasoningPick: (kind, mode) => set((s) => ({ reasoningPick: { ...s.reasoningPick, [kind]: mode } })),
  setSessionReasoning: async (id, mode) => {
    const reasoningMode = mode === 'auto' ? null : mode
    if (holdUnsent(set, get, id, { reasoningMode })) return
    set((s) => ({ sessions: s.sessions.map((c) => (c.id === id ? { ...c, reasoningMode } : c)) }))
    await sessionsApi.update(id, { reasoningMode: mode }).catch(() => get().loadSessions())
  },
  brand: { name: 'KloudChat', logo: '' },
  refreshConfig: async () => {
    const c = await authConfig.get().catch(() => null)
    if (!c) return
    applyBrand(c.brand)
    setMaxUploadMb(c.upload?.maxMb)
    setMediaUpload(c.upload)
    set({
      brand: c.brand,
      enabledKinds: (c.enabledKinds ?? ['chat']) as SessionKind[],
      apiSuperAgent: Boolean(c.apiSuperAgentEnabled),
      idleTimeoutMinutes: c.idleTimeoutMinutes ?? 0,
      dictationEnabled: Boolean(c.dictationEnabled),
      passwordMinLength: c.password?.minLength ?? DEFAULT_PASSWORD_MIN,
      strictLocalWebSearch: c.privacy?.strictLocalWebSearch ?? 'ask',
      internalDataStrictLocal: Boolean(c.privacy?.internalDataStrictLocal),
    })
  },
  strictLocalWebSearch: 'ask',
  internalDataStrictLocal: false,
  imageEdit: null,
  setImageEdit: (source) => set({ imageEdit: source }),
  editImage: async (sessionId, prompt, source) => {
    let id: string
    try {
      id = await get().ensureSession(sessionId)
    } catch (err) {
      set({ mediaError: errorMessage(err, tr('이미지를 수정하지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
      return
    }
    const { promptId, answerId } = beginMediaTurn(set, id, prompt)
    beginRun(set, id)
    try {
      const session = get().sessions.find((c) => c.id === id)
      const rows = await sessionsApi.images(id, {
        prompt,
        model: imageModelId(session, get().modelByKind) || undefined,
        aspect: '1:1',
        style: '',
        count: 1,
        raw: true,
        ...(source.artifactId
          ? { sourceArtifactId: source.artifactId }
          : { sourceFileId: source.fileId ?? undefined }),
      })
      set((s) => ({
        artifacts: [...rows.map(toArtifact), ...s.artifacts],
        imageEdit: s.imageEdit?.sessionId === sessionId ? null : s.imageEdit,
      }))
      finishMediaTurn(set, id, answerId, rows.map((row) => row.id), rows.length < 1)
      await get().loadSessions()
      await get().openSession(id)
    } catch (err) {
      failMediaTurn(set, id, promptId, answerId, mediaFailure(err, tr('이미지를 수정하지 못했습니다. 잠시 뒤 다시 시도하세요.'), tr))
    } finally {
      endRun(set, id)
    }
  },
  passwordMinLength: DEFAULT_PASSWORD_MIN,
  enabledKinds: ['chat', 'report', 'slides'],
  apiSuperAgent: false,
  avOptions: {
    durationSec: 30,
    audioKind: 'narration',
    voice: 'alloy',
  },
  setAvOptions: (patch) => set((s) => ({ avOptions: { ...s.avOptions, ...patch } })),

  openArtifactId: null,
  clearMediaError: () => set({ mediaError: null }),

  /** Refetches on open, so the panel never edits a stale copy. */
  openArtifact: (id) => {
    const open = () => {
      set({ openArtifactId: id })
      if (id) void get().refreshArtifact(id)
    }
    // closing an office document, or opening another, asks first about its unsaved edits
    if (get().openArtifactId && get().openArtifactId !== id && officeDirty()) {
      void leaveOffice().then((go) => go && open())
      return
    }
    open()
  },

  artifactVersions: {},
  noteArtifactVersion: (id, version) =>
    set((s) => (s.artifactVersions[id] === version ? s : { artifactVersions: { ...s.artifactVersions, [id]: version } })),
  refreshArtifact: async (id) => {
    const row = await artifactsApi.get(id).catch(() => null)
    if (!row) return null
    const fresh = toArtifact(row)
    set((s) => ({
      artifacts: s.artifacts.some((a) => a.id === id)
        ? s.artifacts.map((a) => (a.id === id ? fresh : a))
        : [fresh, ...s.artifacts],
    }))
    return fresh
  },

  createProject: async (p) => {
    touchWorkspace()
    const row = await projectsApi.create(p)
    set((s) => ({ projects: [toProject(row), ...s.projects] }))
    return row.id
  },
  updateProject: async (id, patch) => {
    touchWorkspace()
    const before = get().projects.find((p) => p.id === id)
    set((s) => ({ projects: s.projects.map((p) => (p.id === id ? { ...p, ...patch } : p)) }))
    try {
      const row = await projectsApi.update(id, patch as never)
      set((s) => ({ projects: s.projects.map((p) => (p.id === id ? shownProject(row) : p)) }))
      return true
    } catch (err) {
      // The fields this change touched go back to what the server still has.
      if (before) {
        const back = Object.fromEntries(
          Object.keys(patch).map((key) => [key, before[key as keyof Project]]),
        )
        set((s) => ({ projects: s.projects.map((p) => (p.id === id ? { ...p, ...back } : p)) }))
      }
      set({ notice: errorMessage(err, tr('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
      return false
    }
  },
  deleteMany: async (kind, ids) => {
    if (ids.length === 0) return 0
    touchWorkspace()
    const api = {
      projects: projectsApi,
      artifacts: artifactsApi,
      skills: skillsApi,
      agents: agentsApi,
      designs: designsApi,
      connectors: connectorsApi,
    }[kind]
    const { deleted } = await api.removeMany(ids)
    const gone = new Set(ids)
    set((s) => ({
      projects: kind === 'projects' ? s.projects.filter((r) => !gone.has(r.id)) : s.projects,
      artifacts: kind === 'artifacts' ? s.artifacts.filter((r) => !gone.has(r.id)) : s.artifacts,
      skills: kind === 'skills' ? s.skills.filter((r) => !gone.has(r.id)) : s.skills,
      agents: kind === 'agents' ? s.agents.filter((r) => !gone.has(r.id)) : s.agents,
      designs: kind === 'designs' ? s.designs.filter((r) => !gone.has(r.id)) : s.designs,
      connectors:
        kind === 'connectors' ? s.connectors.filter((r) => !gone.has(r.id)) : s.connectors,
      // The server detaches sessions rather than deleting them.
      sessions:
        kind === 'projects'
          ? s.sessions.map((c) => (c.projectId && gone.has(c.projectId) ? { ...c, projectId: null } : c))
          : s.sessions,
    }))
    if (kind === 'projects' || kind === 'designs') {
      // Projects and designs reference each other.
      await get().loadWorkspace()
    }
    // Gallery counts come from a separate query.
    if (kind === 'artifacts') await get().loadArtifacts()
    return deleted
  },

  deleteProject: async (id) => {
    touchWorkspace()
    set((s) => ({
      projects: s.projects.filter((p) => p.id !== id),
      // The server detaches sessions rather than deleting them.
      sessions: s.sessions.map((c) => (c.projectId === id ? { ...c, projectId: null } : c)),
    }))
    await projectsApi.remove(id).catch(async (err) => {
      // The project comes back from the server; say why instead of letting it reappear silently.
      await get().loadWorkspace()
      get().setToast({
        text: errorMessage(err, tr('프로젝트를 삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.')),
        action: { label: tr('다시 시도'), run: () => void get().deleteProject(id) },
      })
    })
  },

  uploadFile: async (file, opts) => {
    touchWorkspace()
    // A file for an unsent conversation creates it: the file belongs to that conversation.
    if (opts?.sessionId) opts = { ...opts, sessionId: await get().ensureSession(opts.sessionId) }
    const row = await filesApi.upload(file, opts)
    if (opts?.projectId) {
      set((s) => ({
        projects: s.projects.map((p) =>
          p.id === opts.projectId ? { ...p, files: [toProjectFile(row), ...p.files] } : p,
        ),
      }))
    }
    return row
  },
  refreshProjectFile: (row) =>
    set((s) => ({
      projects: s.projects.map((p) =>
        p.files.some((f) => f.id === row.id)
          ? { ...p, files: p.files.map((f) => (f.id === row.id ? toProjectFile(row) : f)) }
          : p,
      ),
    })),
  addProjectFile: (projectId, row) =>
    set((s) => ({
      projects: s.projects.map((p) =>
        p.id === projectId
          ? { ...p, files: [toProjectFile(row), ...p.files.filter((f) => f.id !== row.id)] }
          : p,
      ),
    })),
  reindexProject: async (projectId) => {
    const counts = await projectsApi.reindex(projectId)
    const row = await projectsApi.get(projectId)
    set((s) => ({ projects: s.projects.map((p) => (p.id === projectId ? shownProject(row) : p)) }))
    return counts
  },
  addProjectUrl: async (projectId, url) => {
    touchWorkspace()
    const row = await filesApi.addProjectUrl(projectId, url)
    set((s) => ({
      projects: s.projects.map((p) =>
        p.id === projectId ? { ...p, files: [toProjectFile(row), ...p.files] } : p,
      ),
    }))
    return row
  },
  deleteFile: async (id) => {
    touchWorkspace()
    const project = get().projects.find((p) => p.files.some((f) => f.id === id))
    const removed = project?.files.find((f) => f.id === id)
    set((s) => ({
      projects: s.projects.map((p) => ({ ...p, files: p.files.filter((f) => f.id !== id) })),
    }))
    if (!project || !removed) return
    goneRows.add(id)
    const at = project.files.indexOf(removed)
    const putBack = () => {
      goneRows.delete(id)
      set((s) => ({
        projects: s.projects.map((p) =>
          p.id !== project.id || p.files.some((f) => f.id === id)
            ? p
            : { ...p, files: [...p.files.slice(0, at), removed, ...p.files.slice(at)] },
        ),
      }))
    }
    await holdDelete(set, get, {
      label: removed.name,
      restore: () => {
        putBack()
        set({ pendingDelete: null })
      },
      commit: () =>
        filesApi.remove(id).catch((err: unknown) => {
          putBack()
          const failed = tr('삭제하지 못했습니다: {name}').replace('{name}', removed.name)
          set({ notice: errorMessage(err, failed) })
        }),
    })
  },

  ensureDesignTemplates: async () => {
    if (get().designTemplates.length > 0) return
    const rows = await designTemplatesApi.list().catch(() => null)
    if (rows) set({ designTemplates: rows })
  },
  loadArtifacts: async (filter) => {
    const next = sameFilter(filter ?? get().artifactFilter)
    const key = JSON.stringify(next)
    if (artifactsInFlight === key) return
    artifactsInFlight = key
    const epoch = ++artifactsEpoch
    // A new filter clears the grid at once rather than showing the old kind's cards.
    if (JSON.stringify(get().artifactFilter) !== key) {
      set((s) => ({ artifacts: withShown([], s), artifactsLoading: true, artifactFilter: next }))
    }
    const [rows, counts] = await Promise.all([
      artifactsApi.list({ ...next, limit: ARTIFACT_PAGE }).catch(() => null),
      artifactsApi.counts(next.q).catch(() => null),
    ])
    if (artifactsInFlight === key) artifactsInFlight = null
    if (epoch !== artifactsEpoch) return
    set((s) => ({
      artifacts: rows ? withShown(mergeArtifacts(notGone(rows).map(toArtifact), s.artifacts), s) : s.artifacts,
      artifactFilter: next,
      artifactsHasMore: rows ? rows.length === ARTIFACT_PAGE : s.artifactsHasMore,
      artifactCounts: counts ? counts.counts : s.artifactCounts,
      artifactsLoading: false,
      artifactsFailed: rows === null,
      artifactsMoreFailed: false,
    }))
  },
  /** Keyset paging: the order key moves on edit, so an offset would skip or repeat rows. */
  loadMoreArtifacts: async () => {
    const held = get().artifacts
    const last = held.at(-1)
    if (!last || get().artifactsLoadingMore) return
    set({ artifactsLoadingMore: true, artifactsMoreFailed: false })
    const rows = await artifactsApi
      .list({
        ...get().artifactFilter,
        limit: ARTIFACT_PAGE,
        beforeAt: last.updatedAt,
        beforeId: last.id,
      })
      .catch(() => null)
    set((s) => ({
      artifacts: rows
        ? [
            ...s.artifacts,
            ...mergeArtifacts(rows.map(toArtifact), s.artifacts).filter(
              (row) => !s.artifacts.some((a) => a.id === row.id),
            ),
          ]
        : s.artifacts,
      artifactsHasMore: rows ? rows.length === ARTIFACT_PAGE : s.artifactsHasMore,
      artifactsLoadingMore: false,
      // Shown by the gallery under the cards, with 다시 시도.
      artifactsMoreFailed: rows === null,
    }))
  },
  deleteArtifact: async (id) => {
    touchWorkspace()
    const removed = get().artifacts.find((x) => x.id === id)
    set((s) => ({ artifacts: s.artifacts.filter((a) => a.id !== id) }))
    if (!removed) return
    goneRows.add(id)
    const restore = () => {
      goneRows.delete(id)
      set((s) => ({
        artifacts: s.artifacts.some((x) => x.id === id) ? s.artifacts : [removed, ...s.artifacts],
        pendingDelete: null,
      }))
    }
    await holdDelete(set, get, {
      label: nameOf(removed),
      restore,
      // Gallery counts come from a separate query.
      commit: () =>
        artifactsApi
          .remove(id)
          .catch((err: unknown) => {
            goneRows.delete(id)
            set({ notice: errorMessage(err, tr('삭제하지 못했습니다: {name}').replace('{name}', nameOf(removed))) })
          })
          .then(() => get().loadArtifacts()),
    })
  },

  connectors: [],
  updateConnectorEnv: async (id, env) => {
    touchWorkspace()
    // A refused save throws to the form: syncing would only test the old values.
    const row = await connectorsApi.update(id, { env })
    set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? toConnector(row) : c)) }))
    await get().syncConnector(id)
  },
  toggleConnector: async (id) => {
    touchWorkspace()
    const enabled = !get().connectors.find((c) => c.id === id)?.enabled
    set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? { ...c, enabled } : c)) }))
    try {
      const row = await connectorsApi.update(id, { enabled })
      set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? toConnector(row) : c)) }))
    } catch (err) {
      set((s) => ({
        connectors: s.connectors.map((c) => (c.id === id ? { ...c, enabled: !enabled } : c)),
        notice: errorMessage(err, enabled ? tr('MCP 서버를 켜지 못했습니다. 잠시 뒤 다시 시도하세요.') : tr('MCP 서버를 끄지 못했습니다. 잠시 뒤 다시 시도하세요.')),
      }))
    }
  },
  toggleConnectorTool: async (id, tool) => {
    touchWorkspace()
    const current = get()
      .connectors.find((c) => c.id === id)
      ?.tools.find((t) => t.name === tool)
    try {
      const row = await connectorsApi.toggleTool(id, tool, !current?.enabled)
      set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? toConnector(row) : c)) }))
    } catch (err) {
      set({ notice: errorMessage(err, tr('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
    }
  },
  installConnector: async (id, env) => {
    touchWorkspace()
    const row = await connectorsApi.install(id, env)
    set((s) => ({
      connectors: [toConnector(row), ...s.connectors.filter((c) => c.id !== row.id)],
      connectorStore: s.connectorStore.map((e) =>
        e.id === id ? { ...e, installed: true } : e,
      ),
    }))
  },
  patchConnector: async (id, patch) => {
    touchWorkspace()
    const row = await connectorsApi.update(id, patch)
    set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? toConnector(row) : c)) }))
  },
  uninstallConnector: async (id) => {
    touchWorkspace()
    const origin = get().connectors.find((c) => c.id === id)?.originId
    set((s) => ({
      connectors: s.connectors.filter((c) => c.id !== id),
      connectorStore: s.connectorStore.map((e) =>
        e.id === origin ? { ...e, installed: false } : e,
      ),
    }))
    try {
      await connectorsApi.uninstall(id)
    } catch (err) {
      // The row comes back; the screen says why (a shared server others use stays).
      await get().loadWorkspace()
      throw err
    }
  },
  syncConnector: async (id) => {
    touchWorkspace()
    const row = await connectorsApi.sync(id).catch(() => null)
    if (row) set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? toConnector(row) : c)) }))
  },
  addCustomConnector: async (c) => {
    touchWorkspace()
    const row = await connectorsApi.addCustom({
      name: c.name,
      transport: c.transport,
      endpoint: c.endpoint,
      auth: c.auth,
      env: c.env,
      description: '직접 등록한 MCP 서버',
    })
    set((s) => ({ connectors: [toConnector(row), ...s.connectors] }))
  },

  toggleSkill: async (id) => {
    touchWorkspace()
    set((s) => ({
      skills: s.skills.map((sk) => (sk.id === id ? { ...sk, enabled: !sk.enabled } : sk)),
    }))
    try {
      const row = await skillsApi.toggle(id)
      set((s) => ({ skills: s.skills.map((sk) => (sk.id === id ? toSkill(row) : sk)) }))
    } catch (err) {
      set((s) => ({
        skills: s.skills.map((sk) => (sk.id === id ? { ...sk, enabled: !sk.enabled } : sk)),
        notice: errorMessage(err, tr('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')),
      }))
    }
  },
  upsertSkill: async (skill) => {
    touchWorkspace()
    const payload = {
      name: skill.name,
      description: skill.description,
      whenToUse: skill.whenToUse,
      body: (skill as Skill & { body?: string }).body ?? '',
      kinds: skill.kinds,
      requiredTools: skill.requiredTools,
      enabled: skill.enabled,
      visibility: skill.visibility,
      // Only what the form changed: a shipped copy's package fields stay unstored.
      ...(skill.server ? { server: skill.server } : {}),
    }
    const exists = get().skills.some((s) => s.id === skill.id)
    const row = exists ? await skillsApi.update(skill.id, payload) : await skillsApi.create(payload)
    const saved = toSkill(row)
    set((s) => ({
      skills: exists
        ? s.skills.map((x) => (x.id === skill.id ? saved : x))
        : [saved, ...s.skills],
    }))
    return saved
  },
  loadSkillStore: async () => {
    set({ skillStoreLoading: true })
    const rows = await skillsApi.store().catch(() => null)
    set((st) => ({
      skillStore: rows ? rows.map(toStoreSkill) : st.skillStore,
      skillStoreLoading: false,
      skillStoreLoaded: true,
    }))
  },
  installSkill: async (id) => {
    touchWorkspace()
    const row = await skillsApi.install(id)
    const copy = toSkill(row)
    set((st) => ({
      // Install is idempotent server-side; a double press returns the held copy.
      skills: st.skills.some((x) => x.id === copy.id)
        ? st.skills.map((x) => (x.id === copy.id ? copy : x))
        : [copy, ...st.skills],
      skillStore: st.skillStore.map((x) => (x.id === id ? { ...x, installed: true } : x)),
    }))
  },
  deleteSkill: async (id) => {
    touchWorkspace()
    const removed = get().skills.find((x) => x.id === id)
    if (removed) goneRows.add(id)
    set((s) => ({ skills: s.skills.filter((sk) => sk.id !== id) }))
    if (!removed) return
    const restore = () => {
      goneRows.delete(id)
      set((s) => ({
        skills: s.skills.some((x) => x.id === id) ? s.skills : [removed, ...s.skills],
        pendingDelete: null,
      }))
    }
    await holdDelete(set, get, {
      label: nameOf(removed),
      restore,
      commit: () =>
        skillsApi.remove(id).catch((err: unknown) => {
          goneRows.delete(id)
          set({ notice: errorMessage(err, tr('삭제하지 못했습니다: {name}').replace('{name}', nameOf(removed))) })
          return get().loadWorkspace()
        }),
    })
  },

  upsertMemory: async (m) => {
    touchWorkspace()
    const payload = {
      name: m.name,
      description: m.description,
      type: m.type,
      body: m.body,
      scope: m.scope,
      links: m.links,
      pinned: m.pinned,
    }
    const exists = get().memories.some((x) => x.id === m.id)
    const row = exists ? await memoryApi.update(m.id, payload) : await memoryApi.create(payload)
    set((s) => ({
      memories: exists
        ? s.memories.map((x) => (x.id === m.id ? toMemory(row) : x))
        : [toMemory(row), ...s.memories],
    }))
  },
  deleteMemory: async (id) => {
    touchWorkspace()
    const removed = get().memories.find((x) => x.id === id)
    if (removed) goneRows.add(id)
    set((s) => ({ memories: s.memories.filter((m) => m.id !== id) }))
    if (!removed) return
    const restore = () => {
      goneRows.delete(id)
      set((s) => ({
        memories: s.memories.some((x) => x.id === id) ? s.memories : [removed, ...s.memories],
        pendingDelete: null,
      }))
    }
    await holdDelete(set, get, {
      label: nameOf(removed),
      restore,
      commit: () =>
        memoryApi.remove(id).catch((err: unknown) => {
          goneRows.delete(id)
          set({ notice: errorMessage(err, tr('삭제하지 못했습니다: {name}').replace('{name}', nameOf(removed))) })
          return get().loadWorkspace()
        }),
    })
  },
  togglePinMemory: async (id) => {
    touchWorkspace()
    set((s) => ({
      memories: s.memories.map((m) => (m.id === id ? { ...m, pinned: !m.pinned } : m)),
    }))
    try {
      const row = await memoryApi.pin(id)
      set((s) => ({ memories: s.memories.map((m) => (m.id === id ? toMemory(row) : m)) }))
    } catch (err) {
      set((s) => ({
        memories: s.memories.map((m) => (m.id === id ? { ...m, pinned: !m.pinned } : m)),
        notice: errorMessage(err, tr('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')),
      }))
    }
  },

  installAgent: async (a) => {
    touchWorkspace()
    // The server copies the agent and its shared skills; the author's knowledge files stay behind.
    const row = await agentsApi.install(a.id)
    const copy = toAgent(row)
    set((s) => ({
      agents: s.agents.some((x) => x.id === copy.id)
        ? s.agents.map((x) => (x.id === copy.id ? copy : x))
        : [copy, ...s.agents],
    }))
    await get().loadWorkspace()
  },
  upsertAgent: async (a, process) => {
    touchWorkspace()
    const payload = {
      name: a.name,
      slug: a.slug,
      description: a.description,
      model: a.model,
      systemPrompt: a.systemPrompt,
      tools: a.tools,
      skillIds: a.skillIds,
      activeSkillIds: a.activeSkillIds,
      kinds: a.kinds,
      surface: a.surface,
      docFormat: a.docFormat,
      designBrief: a.designBrief ?? '',
      ...(a.formFiles ? { formFiles: a.formFiles } : {}),
      guide: a.guide,
      contact: (a.contact ?? '').trim(),
      starters: a.starters.map((x) => x.trim()).filter(Boolean),
      shareMode: a.shareMode,
      temperature: a.temperature,
      outputLanguage: a.outputLanguage ?? 'auto',
      webSearchDefault: a.webSearchDefault ?? 'auto',
      useMemory: a.useMemory ?? true,
      color: a.color,
      enabled: a.enabled,
      visibility: a.visibility,
      // Only once the form holds a list: null keeps asking what the base asks.
      ...(a.gapQuestions !== undefined ? { gapQuestions: a.gapQuestions } : {}),
      // Its own 진행 과정 설정, or null to follow its template's.
      ...(a.processSettings !== undefined ? { processSettings: a.processSettings } : {}),
    }
    const exists = get().agents.some((x) => x.id === a.id)
    const row = exists
      ? await agentsApi.update(a.id, payload)
      : await agentsApi.create(process ? { ...payload, process } : payload)
    const saved = toAgent(row)
    set((s) => ({
      agents: exists
        ? s.agents.map((x) => (x.id === a.id ? saved : x))
        : [saved, ...s.agents],
    }))
    return saved
  },
  deleteAgent: async (id) => {
    touchWorkspace()
    const removed = get().agents.find((x) => x.id === id)
    if (removed) goneRows.add(id)
    set((s) => ({ agents: s.agents.filter((a) => a.id !== id) }))
    if (!removed) return
    const restore = () => {
      goneRows.delete(id)
      set((s) => ({
        agents: s.agents.some((x) => x.id === id) ? s.agents : [removed, ...s.agents],
        pendingDelete: null,
      }))
    }
    await holdDelete(set, get, {
      label: nameOf(removed),
      restore,
      commit: () =>
        agentsApi.remove(id).catch((err: unknown) => {
          goneRows.delete(id)
          set({ notice: errorMessage(err, tr('삭제하지 못했습니다: {name}').replace('{name}', nameOf(removed))) })
          return get().loadWorkspace()
        }),
    })
  },

  approveUser: (id, monthlyCredits) =>
    applyUserChange(set, get, adminApi.approve(id, monthlyCredits), true),
  rejectUser: (id) => applyUserChange(set, get, adminApi.reject(id), true),
  suspendUser: (id) => applyUserChange(set, get, adminApi.suspend(id), true),
  reinstateUser: (id) => applyUserChange(set, get, adminApi.reinstate(id), true),
  rotateLitellmKey: (id) => applyUserChange(set, get, adminApi.rotateLitellmKey(id)),
  setUserModels: (id, models) => applyUserChange(set, get, adminApi.setUserModels(id, models)),
  removeUser: async (id, purgeFiles = true) => {
    await adminApi.removeUser(id, purgeFiles)
    set((s) => ({ users: s.users.filter((u) => u.id !== id) }))
    void get().loadUsers()
  },
  setUserCredits: (id, monthlyCredits) =>
    applyUserChange(set, get, adminApi.setCredits(id, monthlyCredits), true),
  setUserRole: (id, role) => applyUserChange(set, get, adminApi.setRole(id, role)),
  updateUser: (id, patch) => applyUserChange(set, get, adminApi.updateUser(id, patch), true),
  resetUserPassword: (id, password) =>
    applyUserChange(set, get, adminApi.resetPassword(id, password)),
  replaceLitellmKey: (id, key) => applyUserChange(set, get, adminApi.replaceLitellmKey(id, key)),
}))

useStore.subscribe((s, prev) => {
  const picks = s.user?.preferences.modelByKind
  if (picks === prev.user?.preferences.modelByKind && s.models === prev.models) return
  const next = withAccountPicks(s.modelByKind, s.models, picks)
  if (next !== s.modelByKind) useStore.setState({ modelByKind: next })
})

/** Applies an admin mutation's returned row (a self-edit also updates `user`); `reorders` reloads the page for tab counts and order. */
async function applyUserChange(set: Set, get: Get, pending: Promise<User>, reorders = false) {
  const updated = await pending
  set((s) => ({
    users: s.users.map((u) => (u.id === updated.id ? updated : u)),
    user: s.user?.id === updated.id ? updated : s.user,
  }))
  if (reorders) void get().loadUsers()
}

/* ── helpers ─────────────────────────────────────────────────────────── */

/** The panel's document once `sessionId`'s turn saved `made`: only the conversation on screen changes it. */
function shownFor(s: State, sessionId: string, made: string): string | null {
  return s.activeSessionId === sessionId ? made : s.openArtifactId
}
function showMade(set: Set, sessionId: string, made: string) {
  set((s) => ({ openArtifactId: shownFor(s, sessionId, made) }))
}

type Set = (u: Partial<State> | ((s: State) => Partial<State>)) => void
type Get = () => State

/** Settings the creation request carries that differ between two states of an unsent conversation. */
function changedSettings(sent: Session, now: Session): UnsentPatch {
  return {
    ...(now.model !== sent.model ? { model: now.model } : {}),
    ...(now.routingMode !== sent.routingMode ? { routingMode: now.routingMode } : {}),
    ...((now.localOnly ?? false) !== (sent.localOnly ?? false) ? { localOnly: now.localOnly ?? false } : {}),
    ...(now.projectId !== sent.projectId ? { projectId: now.projectId } : {}),
    ...(now.reasoningMode !== sent.reasoningMode ? { reasoningMode: now.reasoningMode ?? 'auto' } : {}),
  }
}

/** Applies a change to a not-yet-created conversation and keeps it for creation; true if it was one (nothing to send). */
function holdUnsent(set: Set, get: Get, id: string, change: Partial<Session>, patch?: UnsentPatch): boolean {
  const row = get().sessions.find((c) => c.id === id)
  if (!row?.unsent) return false
  const next = { ...row, ...change }
  set((s) => ({ sessions: s.sessions.map((c) => (c.id === id ? next : c)) }))
  if (patch) unsentPatches.set(id, { ...unsentPatches.get(id), ...patch })
  keepUnsent(get().user?.id, next)
  return true
}

/** The template a new conversation starts with: the agent's for this surface, else the project's. */
function startingTemplate(state: State, kind: SessionKind, agent: Agent | undefined, projectId: string | null): string | null {
  const usable = (id: string | null | undefined) =>
    !!id && state.designTemplates.some((row) => row.id === id && row.surface === kind)
  if (usable(agent?.renderTemplateId)) return agent!.renderTemplateId!
  const fromProject = state.projects.find((p) => p.id === projectId)?.renderTemplates?.[kind]
  return usable(fromProject) ? fromProject! : null
}

/** A report written as an HWP or Word file: worked on from then on like a chat's office document
 *  (the server runs its turns as chat turns, `sessions._office_report`). */
function officeReport(state: Pick<State, 'sessions' | 'artifacts'>, sessionId: string): boolean {
  const session = state.sessions.find((c) => c.id === sessionId)
  if (session?.kind !== 'report' || !session.artifactId) return false
  const kind = state.artifacts.find((a) => a.id === session.artifactId)?.kind
  return kind === 'hwp' || kind === 'docx'
}

/** Whether the conversation already has a web report or deck: its turns keep writing it, so a
 *  draft shows while they do. A new document is a file (한글, Word or PowerPoint). */
function hasWebDocument(state: Pick<State, 'sessions' | 'artifacts'>, sessionId: string,
  kind: 'report' | 'deck'): boolean {
  const session = state.sessions.find((c) => c.id === sessionId)
  if (!session?.artifactId) return false
  return state.artifacts.find((a) => a.id === session.artifactId)?.kind === kind
}

/** Draft title while writing: the request's opening words, or on approval the outline's title. */
function draftTitle(
  text: string,
  gate: { approve?: boolean; plan?: Record<string, unknown> },
  placeholder: string,
): string {
  if (!gate.approve) return text.slice(0, 60)
  const planned = gate.plan?.title
  return typeof planned === 'string' && planned.trim() ? planned.trim().slice(0, 60) : placeholder
}

/** The UI's step categories; anything else is a tool call. */
const STEP_TYPES = new Set<Step['type']>(['thinking', 'tool', 'artifact', 'pipeline'])

/** The run a message streams: announced by a `run` event, filled stage by stage. */
function runStarted(
  m: Message,
  e: { runId: string; pipeline?: string; flow?: string; parentId?: string | null; fromStage?: string | null },
): Message {
  const kept = m.run?.id === e.runId ? m.run.stages : []
  return {
    ...m,
    run: {
      id: e.runId, pipeline: e.pipeline, flow: e.flow, status: 'running',
      parentId: e.parentId ?? null, fromStage: e.fromStage ?? null, stages: kept,
    },
  }
}

/** One stage record onto the message's run; a later attempt of the same stage replaces it. */
function withStage(m: Message, stage: PipelineStage): Message {
  const run: PipelineRun = m.run ?? { id: stage.runId ?? '', status: 'running', stages: [] }
  const at = run.stages.findIndex((x) => x.name === stage.name)
  const stages = at >= 0 ? run.stages.map((x, i) => (i === at ? stage : x)) : [...run.stages, stage]
  const status: PipelineRun['status'] =
    stage.status === 'waiting' ? 'waiting' : stage.status === 'failed' ? 'failed'
      : stage.status === 'stopped' ? 'stopped' : run.status
  return { ...m, run: { ...run, status, stages } }
}

/** A stored `routing.run`, when the message carries one. */
function storedRun(routing: unknown): PipelineRun | undefined {
  const run = (routing as { run?: PipelineRun } | null)?.run
  return run && typeof run.id === 'string' && Array.isArray(run.stages) ? run : undefined
}

/** A live run is settled once its stream ends; what it was waiting on stays. */
function settleRun(m: Message): Message {
  return m.run && m.run.status === 'running' ? { ...m, run: { ...m.run, status: 'done' } } : m
}

/** Shown when a stream ends with neither `usage` nor `error`. */
const CUT_OFF = '연결이 끊겨 답변이 중단되었습니다. 다시 시도하세요.'
/** A report or deck whose response dropped while the server still writes it. */
const STILL_WRITING = '연결이 끊겼지만 작성은 계속되고 있습니다. 완료되면 여기에 표시됩니다.'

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

/** Undo window for single deletes; leaving the page flushes pending ones. */
const UNDO_MS = 6_000

/** Swaps the local answer id for the server's once `done` names it, so later ratings and choices resolve. */
function adoptServerId(set: Set, sessionId: string, localId: string, serverId: string) {
  if (localId === serverId) return
  set((s) => ({
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? { ...c, messages: c.messages.map((m) => (m.id === localId ? { ...m, id: serverId } : m)) }
        : c,
    ),
  }))
}

function withoutKey<T>(record: Record<string, T>, key: string): Record<string, T> {
  if (!(key in record)) return record
  const { [key]: _gone, ...rest } = record
  return rest
}

/** Deletes whose requests have not been sent yet, so the page can flush them. */
const pendingDeletes = new Set<() => Promise<unknown>>()

/** Flushes held deletes as the page goes away (`pagehide` on phones), with `keepalive`. */
function flushHeldDeletes(): Promise<unknown> {
  return Promise.allSettled([...pendingDeletes].map((flush) => flush()))
}

if (typeof window !== 'undefined') {
  window.addEventListener('beforeunload', () => void flushHeldDeletes())
  window.addEventListener('pagehide', () => void flushHeldDeletes())
}

/** Whatever the row calls itself: artifacts have titles, the rest have names. */
function nameOf(row: { title?: string; name?: string }): string {
  return row.title ?? row.name ?? ''
}

export type HeldDelete = { label: string; restore: () => void; commit: () => Promise<unknown> }

/** Removes the row from the screen now and sends the request after the undo window. */
async function holdDelete(
  set: Set,
  get: Get,
  { label, restore, commit }: HeldDelete,
) {
  let cancelled = false
  // sent once, by the timer or by whatever flushes first
  const send = async () => {
    if (!pendingDeletes.delete(send) || cancelled) return
    window.clearTimeout(timer)
    if (get().pendingDelete === offer) set({ pendingDelete: null })
    await commit()
  }
  pendingDeletes.add(send)
  const timer = window.setTimeout(() => void send(), UNDO_MS)
  const offer = {
    label,
    undo: () => {
      cancelled = true
      window.clearTimeout(timer)
      pendingDeletes.delete(send)
      restore()
    },
  }
  set({ pendingDelete: offer })
}

function toStep(raw: Record<string, unknown>): Step {
  // `raw.type` is the event name ("step"); the UI category arrives as `category` when the server sets one.
  const category = (raw.category ?? raw.type) as Step['type']
  const step: Step = {
    id: String(raw.id ?? uid('step')),
    type: STEP_TYPES.has(category) ? category : 'tool',
    label: String(raw.label ?? ''),
    status: (raw.status as Step['status']) ?? 'done',
    detail: raw.detail as string | undefined,
    progress: raw.progress as Step['progress'],
    skills: raw.skills as Step['skills'],
    memories: raw.memories as Step['memories'],
    files: raw.files as Step['files'],
    memoriesWritten: raw.memoriesWritten as number | undefined,
    outputs: raw.outputs as Step['outputs'],
    code: typeof raw.code === 'string' ? raw.code : undefined,
    codeAttempt: typeof raw.codeAttempt === 'number' ? raw.codeAttempt : undefined,
    stdout: typeof raw.stdout === 'string' ? raw.stdout : undefined,
    stderr: typeof raw.stderr === 'string' ? raw.stderr : undefined,
    totalMemories: raw.totalMemories as number | undefined,
    personal: raw.personal as string[] | undefined,
    estimatedTokens: raw.estimatedTokens as number | undefined,
    summarisedTurns: raw.summarisedTurns as number | undefined,
    summarised: raw.summarised as boolean | undefined,
    queuePosition: typeof raw.queuePosition === 'number' ? raw.queuePosition : undefined,
  }
  // Stored labels are Korean; rebuilt here in the current language from the structured fields.
  return { ...step, ...retold(step) }
}

/** Names printed before a line switches to counting. */
const NAMES_SHOWN = 6

function named(names: string[], more: '외 {n}건' | '외 {n}개'): string {
  const shown = names.slice(0, NAMES_SHOWN).join(' · ')
  return names.length > NAMES_SHOWN
    ? `${shown} ${tr(more).replace('{n}', String(names.length - NAMES_SHOWN))}`
    : shown
}

function retold(step: Step): Partial<Step> {
  if (step.queuePosition !== undefined) {
    // a complex document turn in line for the in-house server's few slots
    return { label: tr('대기 중 · {n}번째').replace('{n}', String(step.queuePosition)) }
  }
  if (step.summarisedTurns !== undefined) {
    // Older rows carry only the label; the flag is authoritative when present.
    const summarised = step.summarised ?? !step.label.includes('생략')
    return {
      label: tr(
        summarised ? '앞선 대화 {n}개 메시지를 요약해 전달' : '앞선 대화 {n}개 메시지는 길이 때문에 생략',
      ).replace('{n}', String(step.summarisedTurns)),
      detail: tr(
        summarised
          ? '대화가 모델이 처리할 수 있는 길이를 넘어 오래된 메시지는 요약해 전달했습니다.'
          : '요약을 만들지 못해 오래된 메시지는 전달하지 않았습니다.',
      ),
    }
  }
  if (step.personal) {
    return {
      label: tr('개인 맞춤 설정 적용'),
      detail: step.personal.map((part) => tr(part)).join(' · '),
    }
  }
  if (step.memoriesWritten !== undefined) {
    return {
      label: tr.n('메모리 {n}건 저장', step.memoriesWritten),
      detail: tr('자동 메모리에 추가됨'),
    }
  }
  if (step.memories) {
    const detail = named(step.memories, '외 {n}건')
    return {
      label: tr.n('메모리 {n}건 참고', step.memories.length),
      detail:
        step.totalMemories && step.totalMemories > step.memories.length
          ? `${detail} · ${tr('저장된 {total}건 중 최근 {n}건')
              .replace('{total}', String(step.totalMemories))
              .replace('{n}', String(step.memories.length))}`
          : detail,
    }
  }
  if (step.files) {
    const subject =
      step.id === 'context-knowledge'
        ? tr('프로젝트 지식')
        : step.id === 'context-earlier'
          ? tr('이전 메시지 첨부')
          : tr('첨부 파일')
    // A picture the model saw counts as included, as on the server.
    const short = step.files.filter((file) => file.state !== 'included' && file.state !== 'picture')
    const cut = short.filter((file) => file.state === 'truncated').length
    const reading = short.filter((file) => file.state === 'reading').length
    const watching = short.filter((file) => file.state === 'watching').length
    const dropped = short.length - cut - reading - watching
    const fates = [
      ...(cut ? [tr('{n}개 일부 반영').replace('{n}', String(cut))] : []),
      ...(reading ? [tr('{n}개 텍스트 인식 중').replace('{n}', String(reading))] : []),
      ...(watching ? [tr.n('{n}개 영상 분석 중', watching)] : []),
      ...(dropped ? [tr('{n}개 제외').replace('{n}', String(dropped))] : []),
    ]
    const notes: Record<string, string> = {
      omitted: '{name} · 분량 초과로 제외',
      reading: '{name} 텍스트 인식 중',
      watching: '{name} 영상 분석 중',
      picture_unseen: '{name} · 이 모델은 이미지를 볼 수 없음',
    }
    const note = (file: NonNullable<Step['files']>[number]) =>
      file.state === 'truncated'
        ? tr('{name} · {kept}자만 반영')
            .replace('{name}', file.name)
            .replace('{kept}', file.keptChars.toLocaleString())
        : tr(notes[file.state] ?? '{name} · 읽지 못함').replace('{name}', file.name)
    return {
      label: fates.length
        ? `${tr('{subject} {n}개 중').replace('{subject}', subject).replace('{n}', String(step.files.length))} ${fates.join(', ')}`
        : tr('{subject} {n}개 반영')
            .replace('{subject}', subject)
            .replace('{n}', String(step.files.length)),
      detail: named(
        short.length ? short.map(note) : step.files.map((file) => file.name),
        '외 {n}개',
      ),
    }
  }
  return {}
}

function appliedSkillsStep(event: {
  skills: {
    id: string
    name: string
    catalogKey: string | null
    estimatedTokens: number
  }[]
  estimatedTokens?: number
}): Step {
  const total =
    event.estimatedTokens ??
    event.skills.reduce((sum, skill) => sum + (skill.estimatedTokens || 0), 0)
  return {
    id: 'skills-applied',
    type: 'thinking',
    label: tr.n('스킬 {n}개 적용', event.skills.length),
    status: 'done',
    detail: `${event.skills.map((skill) => tr(skill.name)).join(' · ')} · ${tr.n('약 {n} 토큰', total)}`,
    skills: event.skills,
    estimatedTokens: total,
  }
}

function upsertStep(steps: Step[] | undefined, step: Step): Step[] {
  const current = steps ?? []
  return current.some((item) => item.id === step.id)
    ? current.map((item) => (item.id === step.id ? step : item))
    : [...current, step]
}

function toMessage(raw: MessageRow): Message {
  return {
    id: raw.id,
    persisted: true,
    role: raw.role,
    content: raw.content || raw.variants?.find((v) => v.content)?.content || '',
    createdAt: raw.createdAt,
    model: raw.model,
    routing: raw.routing ?? undefined,
    steps: raw.steps?.map((s) => toStep(s as Record<string, unknown>)),
    run: storedRun(raw.routing),
    attachments: raw.attachments?.map((a) =>
      typeof a === 'string'
        ? { name: a, size: '', type: '' }
        : (a as MessageAttachment),
    ),
    usage: raw.usage ?? undefined,
    startedFrom: raw.startedFrom ?? undefined,
    artifactIds: raw.artifactIds ?? undefined,
    artifactVersion: raw.artifactVersion ?? undefined,
    failure: raw.failure ?? undefined,
    liked: raw.rating ?? null,
    superseded: raw.superseded ?? undefined,
  }
}

/** Merges a listed row over the held one: the list has no transcript or chat document, so those stay. */
function listedSession(raw: SessionRow, held: Session | undefined): Session {
  const fresh = toSession(raw, held?.messages)
  return fresh.artifactId === null && held?.artifactId ? { ...fresh, artifactId: held.artifactId } : fresh
}

function toSession(raw: SessionRow, keepMessages?: Message[]): Session {
  return {
    id: raw.id,
    kind: raw.kind,
    title: raw.title || tr('새 작업'),
    projectId: raw.projectId,
    agentId: raw.agentId,
    pipelineId: raw.pipelineId ?? null,
    model: raw.model,
    routingMode: raw.routingMode ?? 'manual',
    localOnly: raw.localOnly ?? false,
    reasoningMode: raw.reasoningMode ?? null,
    artifactId: raw.artifactId,
    pending: raw.pending ?? null,
    renderTemplateId: raw.renderTemplateId ?? null,
    formFiles: raw.formFiles ?? null,
    skillIds: raw.skillIds ?? [],
    pinned: raw.pinned,
    createdAt: raw.createdAt,
    updatedAt: raw.updatedAt,
    messages: raw.messages ? raw.messages.map(toMessage) : (keepMessages ?? []),
    preview: raw.preview,
    messageCount: raw.messageCount,
    made: raw.made ?? null,
  }
}

/* ── wire row → component shape ──────────────────────────────────────── */

/** Exact for small files: an empty one reads 「0 B」, not 「1 KB」. */
const bytes = (n: number) => fileSize(n)

function toProjectFile(f: FileRow): ProjectFile {
  return {
    id: f.id,
    name: f.name,
    size: bytes(f.size),
    type: f.mime || f.name.split('.').pop() || '',
    addedAt: f.createdAt,
    tokens: f.tokens,
    sourceUrl: f.sourceUrl,
    preview: f.preview,
    error: f.error,
    indexed: f.indexed,
    ocrState: f.ocrState,
    ocrTotal: f.ocrTotal,
    ocrDone: f.ocrDone,
    ocrReview: f.ocrReview,
    mediaState: f.mediaState,
    mediaStage: f.mediaStage,
    mediaDone: f.mediaDone,
    mediaTotal: f.mediaTotal,
    mediaDuration: f.mediaDuration,
  }
}

function toProject(p: ProjectRow): Project {
  return {
    id: p.id,
    name: p.name,
    description: p.description,
    emoji: p.emoji,
    instructions: p.instructions,
    files: p.files.map(toProjectFile),
    sessionIds: p.sessionIds,
    skillIds: p.skillIds,
    designSystemId: p.designSystemId ?? null,
    renderTemplates: p.renderTemplates ?? {},
    formFiles: Object.fromEntries(Object.entries(p.formFiles ?? {}).filter(([, v]) => !!v)) as Project['formFiles'],
    formRows: p.formRows ?? [],
    designBrief: p.designBrief ?? '',
    strictLocalWebSearch: p.strictLocalWebSearch ?? null,
    updatedAt: p.updatedAt,
  }
}

export function toArtifact(a: ArtifactRow): Artifact {
  return {
    id: a.id,
    title: a.title,
    version: a.version,
    createdAt: a.createdAt,
    updatedAt: a.updatedAt,
    sessionId: a.sessionId,
    projectId: a.projectId,
    kind: a.kind,
    // `data` holds the kind-specific body, which the union carries at the top level.
    ...(a.data ?? {}),
    // After the spread, so a body carrying the key cannot decide it.
    partial: a.partial === true,
    ...(a.section ? { section: a.section } : {}),
  } as Artifact
}

/** Listing cards laid over held full copies: a full body wins while its version matches. */
/** The page of artifacts plus the held rows a screen still needs: the open document and the open
 *  conversation's own. In front, so the last row stays the page's (the cursor of the next one). */
function withShown(page: Artifact[], s: State): Artifact[] {
  const listed = new Set(page.map((a) => a.id))
  const shown = s.sessions.find((c) => c.id === s.activeSessionId)
  const named = new Set(shown?.messages.flatMap((m) => m.artifactIds ?? []) ?? [])
  const kept = s.artifacts.filter((a) => !listed.has(a.id) && !goneRows.has(a.id) &&
    (a.id === s.openArtifactId || (shown && (a.sessionId === shown.id || a.id === shown.artifactId || named.has(a.id)))))
  return [...kept, ...page]
}

/** A project as the server has it, less the files deleted here inside their undo window. */
function shownProject(row: ProjectRow): Project {
  const project = toProject(row)
  return { ...project, files: notGone(project.files) }
}

function mergeArtifacts(incoming: Artifact[], held: Artifact[]): Artifact[] {
  const byId = new Map(held.map((a) => [a.id, a]))
  return incoming.map((row) => {
    const mine = byId.get(row.id)
    if (!row.partial || !mine || mine.partial) return row
    return {
      ...mine,
      title: row.title,
      version: row.version,
      updatedAt: row.updatedAt,
      sessionId: row.sessionId,
      projectId: row.projectId,
      partial: mine.version !== row.version,
    } as Artifact
  })
}

function toSkill(s: SkillRow): Skill {
  return {
    id: s.id,
    name: s.name,
    slug: s.slug,
    description: s.description,
    whenToUse: s.whenToUse,
    body: s.body ?? '',
    catalogKey: s.catalogKey ?? null,
    requiredTools: s.requiredTools ?? [],
    estimatedTokens: s.estimatedTokens ?? 0,
    source: (s.source as Skill['source']) ?? 'personal',
    kinds: (s.kinds ?? []) as SessionKind[],
    enabled: s.enabled,
    visibility: (s.visibility as Skill['visibility']) ?? 'private',
    installs: s.installs ?? 0,
    originId: s.originId ?? null,
    originOwnerName: s.originOwnerName ?? '',
    originOfficial: s.originOfficial ?? false,
    edited: s.edited ?? false,
    version: s.version,
    updatedAt: s.updatedAt,
    scripts: s.scripts ?? [],
    server: s.server,
    scriptFiles: s.scriptFiles ?? [],
    review: s.review ?? '',
    reviewNote: s.reviewNote ?? '',
    listed: s.listed !== false,
  }
}

function toStoreSkill(s: StoreSkillRow): StoreSkill {
  return {
    ...toSkill(s),
    ownerId: s.ownerId,
    ownerName: s.ownerName,
    official: s.official ?? false,
    installed: s.installed ?? false,
  }
}

function toMemory(m: MemoryRow): MemoryEntry {
  return {
    id: m.id,
    name: m.name,
    description: m.description,
    type: m.type as MemoryEntry['type'],
    body: m.body,
    scope: m.scope,
    links: m.links,
    pinned: m.pinned,
    updatedAt: m.updatedAt,
  }
}

function toAgent(a: AgentRow): Agent {
  return {
    ownerId: a.ownerId,
    ownerName: a.ownerName,
    id: a.id,
    name: a.name,
    slug: a.slug,
    description: a.description,
    model: a.model,
    systemPrompt: a.systemPrompt,
    tools: a.tools,
    skillIds: a.skillIds,
    activeSkillIds: a.activeSkillIds ?? [],
    kinds: a.kinds as SessionKind[],
    surface: (a.surface ?? null) as SessionKind | null,
    renderTemplateId: a.renderTemplateId ?? null,
    docFormat: a.docFormat ?? null,
    designSystemId: a.designSystemId ?? null,
    designName: a.designName ?? '',
    designBrief: a.designBrief ?? '',
    formFiles: a.formFiles ?? {},
    guide: a.guide ?? '',
    contact: a.contact ?? '',
    publication: a.publication ?? null,
    starters: a.starters ?? [],
    shareMode: a.shareMode ?? 'open',
    sealed: a.sealed ?? false,
    temperature: a.temperature,
    outputLanguage: a.outputLanguage ?? 'auto',
    webSearchDefault: a.webSearchDefault ?? 'auto',
    useMemory: a.useMemory ?? true,
    color: a.color,
    enabled: a.enabled,
    visibility: a.visibility as Agent['visibility'],
    installs: a.installs,
    catalogKey: a.catalogKey ?? null,
    pipelineId: a.pipelineId ?? null,
    originId: a.originId ?? null,
    official: a.official ?? false,
    installed: a.installed ?? false,
    runs: a.runs,
    hasKnowledge: a.hasKnowledge,
    updatedAt: a.updatedAt,
    baseKey: a.baseKey ?? null,
    checkSkills: a.checkSkills ?? null,
    checkOptions: a.checkOptions ?? null,
    bundles: a.bundles ?? null,
    gapQuestions: a.gapQuestions ?? null,
    inheritedQuestions: a.inheritedQuestions ?? [],
    processSettings: a.processSettings ?? null,
    inheritedSettings: a.inheritedSettings,
    baseQuestions: a.baseQuestions ?? [],
    process: a.process ?? null,
  }
}

function toConnector(c: ConnectorRow): Connector {
  return {
    id: c.id,
    name: c.name,
    slug: c.slug,
    description: c.description,
    category: c.category,
    transport: c.transport as Connector['transport'],
    endpoint: c.endpoint,
    auth: c.auth as Connector['auth'],
    status: c.status as Connector['status'],
    installed: c.installed,
    enabled: c.enabled,
    kinds: c.kinds as SessionKind[],
    tools: c.tools.map((t) => ({
      name: t.name,
      description: t.description,
      summary: t.summary ?? '',
      readOnly: t.readOnly,
      enabled: t.enabled,
    })),
    envKeys: c.envKeys ?? [],
    official: c.official,
    byDefault: !!c.byDefault,
    visibility: c.visibility ?? 'private',
    originId: c.originId ?? null,
    originOwnerName: c.originOwnerName ?? '',
    originGone: !!c.originGone,
    requiredEnv: c.requiredEnv ?? [],
    listed: c.listed ?? true,
    toolsKeyVar: c.toolsKeyVar ?? '',
    toolsKeyFeature: c.toolsKeyFeature ?? '',
    sharedEnv: c.sharedEnv ?? {},
    installs: c.installs ?? 0,
    icon: '🔌',
    color: '#6b7280',
    lastSyncAt: c.lastSyncAt,
    error: c.error ?? undefined,
  }
}

/** The panel's open document as a turn carries it (`openArtifact`), so server edits target it; local drafts are not sent. */
function openTarget(get: Get): OpenArtifact | undefined {
  const id = get().openArtifactId
  if (!id) return undefined
  const artifact = get().artifacts.find((a) => a.id === id)
  if (artifact?.draft) return undefined
  const version = get().artifactVersions[id] ?? artifact?.version
  return version ? { id, version } : { id }
}

async function streamTurn(
  set: Set,
  get: Get,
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
            const { costRouting: _costRouting, ...privacy } = previous ?? {}
            return { ...m, model: null, routing: { ...privacy, ...origin } }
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
                ? {
                    ...event,
                    costRouting:
                      m.routing && 'action' in m.routing
                        ? m.routing.costRouting ?? event.costRouting
                        : event.costRouting,
                  }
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
        case 'model_route': {
          // Only the adaptive-routing event carries this complete shape.
          if (!event.decision || !event.requestedModel || !event.selectedModel) break
          const { type: _type, ...costRouting } = event
          patch((m) => ({
            ...m,
            model: event.executedModel ?? event.selectedModel,
            routing: m.routing && 'action' in m.routing
              ? { ...m.routing, costRouting }
              : {
                  requestedModels: [event.requestedModel],
                  routedModels: [event.selectedModel],
                  effectiveModels: [event.selectedModel],
                  actualModels: event.executedModel ? [event.executedModel] : [],
                  actualModel: event.executedModel,
                  action: 'none',
                  dataBoundary: 'unknown',
                  costRouting,
                },
          }))
          break
        }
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
        const renewed = await renewSession()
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
function setPending(
  set: Set,
  sessionId: string,
  next: (current: PendingPlan | null) => PendingPlan | null,
) {
  set((s) => ({
    sessions: s.sessions.map((c) =>
      c.id === sessionId ? { ...c, pending: next(c.pending ?? null) } : c,
    ),
  }))
}

async function streamReport(
  set: Set,
  get: Get,
  sessionId: string,
  text: string,
  model: string,
  activatedSkillIds?: string[],
  /** `approve` turns a proposal into a document and decides whether a draft artifact is shown at all. */
  gate: {
    approve?: boolean
    answers?: Record<string, string>
    webSearch?: WebSearchSetting
    includeFigures?: boolean
    /** The file picked on the screen; kept on the waiting card. */
    outputFormat?: TurnOutput
    plan?: Record<string, unknown>
    /** Resent with the approval: the server assembles context fresh per request. */
    attachments?: string[]
    attachmentRoles?: Record<string, FormRole>
    savedFormsOff?: FormKind[]
    renderTemplateId?: string
    /** 「이 단계부터 다시 실행」: streams the rerun instead of a turn, into the document already open. */
    rerun?: { runId: string; fromStage: string; label: string; answers?: Record<string, string> }
    /** The question asked again with the answer to its search card. */
    retryOf?: string
    searchConsent?: SearchConsentAnswer
  } = {},
) {
  const draftId = uid('a')
  let assistantId = uid('m')
  const now = new Date().toISOString()

  const draft: Artifact = {
    id: draftId,
    kind: 'report',
    // Approval text is an instruction, not a title: the outline's title stands in until the server names it.
    title: draftTitle(text, gate, tr('보고서 작성 중')),
    version: 1,
    createdAt: now,
    updatedAt: now,
    sessionId,
    projectId: get().sessions.find((s) => s.id === sessionId)?.projectId ?? null,
    sections: [],
    sources: [],
    research: undefined,
    citationStyle: 'APA',
    wordCount: 0,
  }

  // What was open before, back on screen when a stop leaves nothing stored.
  const before = {
    artifactId: get().sessions.find((c) => c.id === sessionId)?.artifactId ?? null,
    open: get().openArtifactId,
  }
  // The document the person sees, sent with the turn before a draft takes the panel.
  const opened = openTarget(get)
  // A planning pass produces no document, so it opens none; a rerun writes into the one there is.
  // A report written as an HWP or Word file shows no HTML draft: the file opens when written.
  // Only a conversation that already has a web report writes HTML (the server keeps that document's kind).
  const asFile = !hasWebDocument(get(), sessionId, 'report')
  const willWrite = gate.approve === true && !gate.rerun && !asFile
  // Approved outline spent; a new proposal arrives as its own event.
  if (gate.approve === true) setPending(set, sessionId, () => null)
  const targetId = gate.rerun
    ? (get().sessions.find((c) => c.id === sessionId)?.artifactId ?? draftId)
    : draftId
  set((s) => ({
    running: { ...s.running, [sessionId]: noop },
    ...(willWrite ? { artifacts: [draft, ...s.artifacts], openArtifactId: draftId } : {}),
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? {
            ...c,
            ...(willWrite ? { artifactId: draftId } : {}),
            messages: [
              ...c.messages,
              { id: assistantId, role: 'assistant' as const, content: '', createdAt: now },
            ],
          }
        : c,
    ),
  }))

  const patchReport = (fn: (a: ReportArtifact) => ReportArtifact) =>
    set((s) => ({
      artifacts: s.artifacts.map((a) =>
        a.id === targetId && a.kind === 'report' ? fn(a) : a,
      ),
    }))

  const controller = new AbortController()
  beginRun(set, sessionId, () => controller.abort())
  // Whether the turn ended with `usage`/`error`/`proposal`/`needs`. See CUT_OFF.
  let settled = false
  // The server took the turn: a dropped response leaves it writing there.
  let accepted = false
  let followDetachedTurn = false

  try {
    for await (const e of gate.rerun ? streamRerun(
      sessionId,
      gate.rerun.runId,
      { fromStage: gate.rerun.fromStage, ...(gate.rerun.answers ? { answers: gate.rerun.answers } : {}) },
      controller.signal,
    ) : streamSession(
      sessionId,
      {
        content: text,
        model,
        activatedSkillIds,
        renderTemplateId: gate.renderTemplateId,
        approve: gate.approve,
        answers: gate.answers,
        webSearch: gate.webSearch,
        includeFigures: gate.includeFigures,
        outputFormat: gate.outputFormat,
        attachments: gate.attachments,
        attachmentRoles: gate.attachmentRoles,
        savedFormsOff: gate.savedFormsOff,
        plan: gate.plan,
        openArtifact: opened,
        retryOf: gate.retryOf,
        searchConsent: gate.searchConsent,
        reasoning: turnReasoning(get, sessionId),
      },
      controller.signal,
    )) {
      accepted = true
      switch (e.type) {
        // The turn planned or asked; nothing was written.
        case 'proposal':
          settled = true
          setPending(set, sessionId, (p) => ({
            stage: 'outline',
            request: text,
            attachments: gate.attachments ?? p?.attachments ?? [],
            answers: p?.answers ?? {},
            plan: e.plan,
            output: (gate.outputFormat === 'pptx' ? undefined : gate.outputFormat) ?? p?.output,
          }))
          break
        case 'needs':
          settled = true
          setPending(set, sessionId, (p) => ({
            stage: 'clarify',
            request: text,
            attachments: gate.attachments ?? p?.attachments ?? [],
            answers: p?.answers ?? {},
            questions: e.questions,
            output: (gate.outputFormat === 'pptx' ? undefined : gate.outputFormat) ?? p?.output,
          }))
          break
        case 'skills_applied':
          patchMessage(set, sessionId, assistantId, (message) => ({
            ...message,
            steps: upsertStep(message.steps, appliedSkillsStep(e)),
          }))
          break
        // Research would search first: the card asks before anything is sent.
        case 'search_consent':
          settled = true
          patchMessage(set, sessionId, assistantId, (m) => ({ ...m, content: e.content, routing: e.routing }))
          adoptServerId(set, sessionId, assistantId, e.messageId)
          assistantId = e.messageId
          break
        case 'title':
          patchReport((a) => ({ ...a, title: e.title }))
          break
        case 'design':
          // Saved report's look, so the draft does not change under the reader when the document arrives.
          patchReport((a) => ({ ...a, design: e.design }))
          break
        case 'sources':
          patchReport((a) => ({ ...a, sources: e.sources }))
          break
        case 'research':
          patchReport((a) => ({ ...a, research: e.research }))
          break
        case 'section':
          patchReport((a) => {
            const at = a.sections.findIndex((x) => x.id === e.sectionId)
            const next: ReportSection = {
              id: e.sectionId,
              heading: e.heading,
              level: 1,
              status: e.done ? 'done' : 'pending',
              content: e.content,
            }
            const sections =
              at >= 0
                ? a.sections.map((x, i) => (i === at ? next : x))
                : [...a.sections, next]
            return {
              ...a,
              sections,
              wordCount: sections.reduce((n, x) => n + x.content.split(/\s+/).filter(Boolean).length, 0),
            }
          })
          break
        case 'run':
          patchMessage(set, sessionId, assistantId, (m) => runStarted(m, e))
          break
        case 'done':
          if (gate.rerun && e.messageId) {
            adoptServerId(set, sessionId, assistantId, e.messageId)
            assistantId = e.messageId
          }
          break
        case 'delta':
          // an edit made in place with the document tools answers in words, as a chat does
          patchMessage(set, sessionId, assistantId, (m) => ({ ...m, content: (m.content ?? '') + e.text }))
          break
        case 'step':
          if (e.stage) {
            const stage = e.stage
            patchMessage(set, sessionId, assistantId, (m) => withStage(m, stage))
            break
          }
          if (e.artifactId && e.status === 'done') {
            // a document tool saved a version mid-turn: the panel shows it now
            void get().refreshArtifact(e.artifactId)
          }
          set((s) => ({
            sessions: s.sessions.map((c) =>
              c.id === sessionId
                ? {
                    ...c,
                    messages: c.messages.map((m) => {
                      if (m.id !== assistantId) return m
                      const step = toStep(e as unknown as Record<string, unknown>)
                      const steps = m.steps ?? []
                      const at = steps.findIndex((x) => x.id === step.id)
                      return {
                        ...m,
                        steps: at >= 0 ? steps.map((x, i) => (i === at ? step : x)) : [...steps, step],
                      }
                    }),
                  }
                : c,
            ),
          }))
          break
        case 'usage':
          settled = true
          chargeCredits(set, e.credits)
          break
        case 'error':
          settled = true
          patchMessage(set, sessionId, assistantId, (m) => ({ ...m, content: e.message }))
          break
        case 'artifact':
          // The server's copy replaces the draft; fetched in full since the panel needs the document.
          await Promise.all([get().loadArtifacts(), get().refreshArtifact(e.artifactId)])
          // The answer names what it made, so its result card shows before a reload.
          patchMessage(set, sessionId, assistantId, (m) => ({ ...m, artifactIds: [e.artifactId] }))
          set((s) => ({
            artifacts: s.artifacts.filter((a) => a.id !== draftId),
            openArtifactId: shownFor(s, sessionId, e.artifactId),
            sessions: s.sessions.map((c) =>
              c.id === sessionId ? { ...c, artifactId: e.artifactId } : c,
            ),
          }))
          break
      }
    }
  } catch (err) {
    settled = true
    // A refused rerun stored nothing: its placeholder answer goes, and the stage row says why.
    if (gate.rerun && refusedBeforeWrite(err)) {
      set((s) => ({
        sessions: s.sessions.map((c) =>
          c.id === sessionId ? { ...c, messages: c.messages.filter((m) => m.id !== assistantId) } : c,
        ),
      }))
      throw err
    }
    if (err instanceof DOMException && err.name === 'AbortError') {
      // Stopped: the server stores no half-written document, so the draft goes too.
      patchMessage(set, sessionId, assistantId, (m) => ({ ...m, failure: 'stopped' }))
      if (willWrite) {
        set((s) => ({
          artifacts: s.artifacts.filter((a) => a.id !== draftId),
          openArtifactId: s.openArtifactId === draftId ? (s.activeSessionId === sessionId ? before.open : null) : s.openArtifactId,
          sessions: s.sessions.map((c) =>
            c.id === sessionId && c.artifactId === draftId
              ? { ...c, artifactId: before.artifactId }
              : c,
          ),
        }))
      }
    } else if (accepted && !refusedBeforeWrite(err)) {
      // The response dropped, not the turn: it is still being written on the server.
      followDetachedTurn = true
    } else {
      patchMessage(set, sessionId, assistantId, (m) => ({
        ...m,
        error: errorMessage(err, tr('보고서를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.')),
      }))
    }
    if (refusedBeforeWrite(err)) throw err
  } finally {
    if (!settled && accepted) followDetachedTurn = true
    else if (!settled) {
      patchMessage(set, sessionId, assistantId, (m) => ({ ...m, error: tr(CUT_OFF) }))
    }
    if (followDetachedTurn) {
      patchMessage(set, sessionId, assistantId, (m) => ({ ...m, content: tr(STILL_WRITING) }))
    }
    patchMessage(set, sessionId, assistantId, (m) => {
      const settledRun = settleRun(m)
      // The server words the rerun's message the same way; shown until the transcript reloads.
      return gate.rerun && !settledRun.content && !settledRun.error
        ? { ...settledRun, content: tr('「{stage}」 단계부터 다시 만들었습니다.').replace('{stage}', gate.rerun.label) }
        : settledRun
    })
    endRun(set, sessionId)
    if (followDetachedTurn) void watchForDetachedDocument(set, get, sessionId, draftId)
    void get().loadSessions()
  }
}

/** A slides turn: slides fill a local draft, replaced by the server's copy at the end. */
async function streamDeck(
  set: Set,
  get: Get,
  sessionId: string,
  text: string,
  model: string,
  activatedSkillIds?: string[],
  /** `approve` turns a proposal into a document and decides whether a draft artifact is shown at all. */
  gate: {
    approve?: boolean
    answers?: Record<string, string>
    webSearch?: WebSearchSetting
    includeFigures?: boolean
    plan?: Record<string, unknown>
    /** Resent with the approval: the server assembles context fresh per request. */
    attachments?: string[]
    attachmentRoles?: Record<string, FormRole>
    savedFormsOff?: FormKind[]
    renderTemplateId?: string
    /** `pptx`: a PowerPoint file the server makes for this turn; web slides send none. */
    outputFormat?: TurnOutput
    /** 「이 단계부터 다시 실행」: streams the rerun instead of a turn, into the document already open. */
    rerun?: { runId: string; fromStage: string; label: string; answers?: Record<string, string> }
    /** The question asked again with the answer to its search card. */
    retryOf?: string
    searchConsent?: SearchConsentAnswer
  } = {},
) {
  const draftId = uid('a')
  let assistantId = uid('m')
  const now = new Date().toISOString()

  const draft: Artifact = {
    id: draftId,
    kind: 'deck',
    // Approval text is an instruction, not a title: the outline's title stands in until the server names it.
    title: draftTitle(text, gate, tr('슬라이드 작성 중')),
    version: 1,
    createdAt: now,
    updatedAt: now,
    sessionId,
    projectId: get().sessions.find((s) => s.id === sessionId)?.projectId ?? null,
    theme: '기본',
    slides: [],
    draft: true,
  }

  // What was open before, back on screen when a stop leaves nothing stored.
  const before = {
    artifactId: get().sessions.find((c) => c.id === sessionId)?.artifactId ?? null,
    open: get().openArtifactId,
  }
  // The document the person sees, sent with the turn before a draft takes the panel.
  const opened = openTarget(get)
  // A planning pass produces no document, so it opens none; a rerun writes into the one there is.
  // A deck is written as a PowerPoint file, which opens when written: only a conversation that
  // already has a web deck shows a draft.
  const willWrite = gate.approve === true && !gate.rerun && hasWebDocument(get(), sessionId, 'deck')
  // Approved outline spent; a new proposal arrives as its own event.
  if (gate.approve === true) setPending(set, sessionId, () => null)
  const targetId = gate.rerun
    ? (get().sessions.find((c) => c.id === sessionId)?.artifactId ?? draftId)
    : draftId
  set((s) => ({
    running: { ...s.running, [sessionId]: noop },
    ...(willWrite ? { artifacts: [draft, ...s.artifacts], openArtifactId: draftId } : {}),
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? {
            ...c,
            ...(willWrite ? { artifactId: draftId } : {}),
            messages: [
              ...c.messages,
              { id: assistantId, role: 'assistant' as const, content: '', createdAt: now },
            ],
          }
        : c,
    ),
  }))

  const patchDeck = (fn: (a: DeckArtifact) => DeckArtifact) =>
    set((s) => ({
      artifacts: s.artifacts.map((a) => (a.id === targetId && a.kind === 'deck' ? fn(a) : a)),
    }))

  const controller = new AbortController()
  beginRun(set, sessionId, () => controller.abort())
  // Whether the turn ended with `usage`/`error`/`proposal`/`needs`. See CUT_OFF.
  let settled = false
  // The server took the turn: a dropped response leaves it writing there.
  let accepted = false
  let followDetachedTurn = false

  try {
    for await (const e of gate.rerun ? streamRerun(
      sessionId,
      gate.rerun.runId,
      { fromStage: gate.rerun.fromStage, ...(gate.rerun.answers ? { answers: gate.rerun.answers } : {}) },
      controller.signal,
    ) : streamSession(
      sessionId,
      {
        content: text,
        model,
        activatedSkillIds,
        renderTemplateId: gate.renderTemplateId,
        approve: gate.approve,
        answers: gate.answers,
        webSearch: gate.webSearch,
        includeFigures: gate.includeFigures,
        ...(gate.outputFormat ? { outputFormat: gate.outputFormat } : {}),
        attachments: gate.attachments,
        attachmentRoles: gate.attachmentRoles,
        savedFormsOff: gate.savedFormsOff,
        plan: gate.plan,
        openArtifact: opened,
        retryOf: gate.retryOf,
        searchConsent: gate.searchConsent,
        reasoning: turnReasoning(get, sessionId),
      },
      controller.signal,
    )) {
      accepted = true
      switch (e.type) {
        // The turn planned or asked; nothing was written.
        case 'proposal':
          settled = true
          setPending(set, sessionId, (p) => ({
            stage: 'outline',
            request: text,
            attachments: gate.attachments ?? p?.attachments ?? [],
            answers: p?.answers ?? {},
            plan: e.plan,
          }))
          break
        case 'needs':
          settled = true
          setPending(set, sessionId, (p) => ({
            stage: 'clarify',
            request: text,
            attachments: gate.attachments ?? p?.attachments ?? [],
            answers: p?.answers ?? {},
            questions: e.questions,
          }))
          break
        case 'skills_applied':
          patchMessage(set, sessionId, assistantId, (message) => ({
            ...message,
            steps: upsertStep(message.steps, appliedSkillsStep(e)),
          }))
          break
        // Research would search first: the card asks before anything is sent.
        case 'search_consent':
          settled = true
          patchMessage(set, sessionId, assistantId, (m) => ({ ...m, content: e.content, routing: e.routing }))
          adoptServerId(set, sessionId, assistantId, e.messageId)
          assistantId = e.messageId
          break
        case 'title':
          patchDeck((a) => ({ ...a, title: e.title }))
          break
        case 'slide':
          patchDeck((a) => {
            const at = a.slides.findIndex((x) => x.id === e.slide.id)
            return {
              ...a,
              slides:
                at >= 0
                  ? a.slides.map((x, i) => (i === at ? e.slide : x))
                  : [...a.slides, e.slide],
            }
          })
          break
        case 'run':
          patchMessage(set, sessionId, assistantId, (m) => runStarted(m, e))
          break
        case 'done':
          if (gate.rerun && e.messageId) {
            adoptServerId(set, sessionId, assistantId, e.messageId)
            assistantId = e.messageId
          }
          break
        case 'delta':
          // an edit made in place with the document tools answers in words, as a chat does
          patchMessage(set, sessionId, assistantId, (m) => ({ ...m, content: (m.content ?? '') + e.text }))
          break
        case 'step':
          if (e.stage) {
            const stage = e.stage
            patchMessage(set, sessionId, assistantId, (m) => withStage(m, stage))
            break
          }
          if (e.artifactId && e.status === 'done') {
            // a document tool saved a version mid-turn: the panel shows it now
            void get().refreshArtifact(e.artifactId)
          }
          set((s) => ({
            sessions: s.sessions.map((c) =>
              c.id === sessionId
                ? {
                    ...c,
                    messages: c.messages.map((m) => {
                      if (m.id !== assistantId) return m
                      const step = toStep(e as unknown as Record<string, unknown>)
                      const steps = m.steps ?? []
                      const at = steps.findIndex((x) => x.id === step.id)
                      return {
                        ...m,
                        steps:
                          at >= 0 ? steps.map((x, i) => (i === at ? step : x)) : [...steps, step],
                      }
                    }),
                  }
                : c,
            ),
          }))
          break
        case 'usage':
          settled = true
          chargeCredits(set, e.credits)
          break
        case 'error':
          settled = true
          patchMessage(set, sessionId, assistantId, (m) => ({ ...m, content: e.message }))
          break
        case 'artifact':
          await Promise.all([get().loadArtifacts(), get().refreshArtifact(e.artifactId)])
          patchMessage(set, sessionId, assistantId, (m) => ({ ...m, artifactIds: [e.artifactId] }))
          set((s) => ({
            artifacts: s.artifacts.filter((a) => a.id !== draftId),
            openArtifactId: shownFor(s, sessionId, e.artifactId),
            sessions: s.sessions.map((c) =>
              c.id === sessionId ? { ...c, artifactId: e.artifactId } : c,
            ),
          }))
          break
      }
    }
  } catch (err) {
    settled = true
    // A refused rerun stored nothing: its placeholder answer goes, and the stage row says why.
    if (gate.rerun && refusedBeforeWrite(err)) {
      set((s) => ({
        sessions: s.sessions.map((c) =>
          c.id === sessionId ? { ...c, messages: c.messages.filter((m) => m.id !== assistantId) } : c,
        ),
      }))
      throw err
    }
    if (err instanceof DOMException && err.name === 'AbortError') {
      // Stopped: the server stores no half-written document, so the draft goes too.
      patchMessage(set, sessionId, assistantId, (m) => ({ ...m, failure: 'stopped' }))
      if (willWrite) {
        set((s) => ({
          artifacts: s.artifacts.filter((a) => a.id !== draftId),
          openArtifactId: s.openArtifactId === draftId ? (s.activeSessionId === sessionId ? before.open : null) : s.openArtifactId,
          sessions: s.sessions.map((c) =>
            c.id === sessionId && c.artifactId === draftId
              ? { ...c, artifactId: before.artifactId }
              : c,
          ),
        }))
      }
    } else if (accepted && !refusedBeforeWrite(err)) {
      // The response dropped, not the turn: it is still being written on the server.
      followDetachedTurn = true
    } else {
      patchMessage(set, sessionId, assistantId, (m) => ({
        ...m,
        error: errorMessage(err, tr('슬라이드를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.')),
      }))
    }
    if (refusedBeforeWrite(err)) throw err
  } finally {
    if (!settled && accepted) followDetachedTurn = true
    else if (!settled) {
      patchMessage(set, sessionId, assistantId, (m) => ({ ...m, error: tr(CUT_OFF) }))
    }
    if (followDetachedTurn) {
      patchMessage(set, sessionId, assistantId, (m) => ({ ...m, content: tr(STILL_WRITING) }))
    }
    patchMessage(set, sessionId, assistantId, (m) => {
      const settledRun = settleRun(m)
      // The server words the rerun's message the same way; shown until the transcript reloads.
      return gate.rerun && !settledRun.content && !settledRun.error
        ? { ...settledRun, content: tr('「{stage}」 단계부터 다시 만들었습니다.').replace('{stage}', gate.rerun.label) }
        : settledRun
    })
    endRun(set, sessionId)
    if (followDetachedTurn) void watchForDetachedDocument(set, get, sessionId, draftId)
    void get().loadSessions()
  }
}

/** Puts the turn's privacy routing on the last user message. */
function markPrompt(set: Set, sessionId: string, routing: PrivacyRouting) {
  set((s) => ({
    sessions: s.sessions.map((c) => {
      if (c.id !== sessionId) return c
      const at = c.messages.map((m) => m.role).lastIndexOf('user')
      if (at < 0) return c
      return { ...c, messages: c.messages.map((m, i) => (i === at ? { ...m, routing } : m)) }
    }),
  }))
}

function patchMessage(set: Set, sessionId: string, messageId: string, fn: (m: Message) => Message) {
  set((s) => ({
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? { ...c, messages: c.messages.map((m) => (m.id === messageId ? fn(m) : m)) }
        : c,
    ),
  }))
}

/** Optimistic prompt row plus an empty answer row. */
function beginMediaTurn(set: Set, sessionId: string, prompt: string) {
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
              { id: promptId, role: 'user' as const, content: prompt, createdAt: now },
              { id: answerId, role: 'assistant' as const, content: '', createdAt: now },
            ],
          }
        : c,
    ),
  }))
  return { promptId, answerId }
}

/** Attaches what came back to the answer row; the charge arrives with the server's copy of the turn. */
function finishMediaTurn(
  set: Set,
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
function failMediaTurn(
  set: Set,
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
function dropMediaTurn(set: Set, sessionId: string, ...ids: string[]) {
  set((s) => ({
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? { ...c, messages: c.messages.filter((m) => !ids.includes(m.id)) }
        : c,
    ),
  }))
}

/** Polls a transcript ending on a user message until answered, the person leaves, or ten minutes
 *  pass (then the question says 「중단됨」 with a resend). */
async function watchForTheAnswer(set: Set, get: Get, sessionId: string) {
  const answered = () => {
    const session = get().sessions.find((c) => c.id === sessionId)
    // A plan waiting on the person (outline, questions) is the turn's answer, not a turn in flight.
    if (session?.pending) return true
    const messages = session?.messages ?? []
    const last = messages[messages.length - 1]
    return !last || last.role !== 'user'
  }
  if (answered() || get().running[sessionId]) return

  let cancelled = false
  let timedOut = false
  beginRun(set, sessionId, () => { cancelled = true })

  try {
    for (let waited = 0; waited < 600_000; waited += 3_000) {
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
async function giveUpOnDetachedTurn(set: Set, get: Get, sessionId: string, draftId?: string) {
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
async function watchForDetachedAnswer(set: Set, get: Get, sessionId: string) {
  for (let waited = 0; waited < 600_000; waited += 3_000) {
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
async function watchForDetachedDocument(set: Set, get: Get, sessionId: string, draftId: string) {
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

/** Deducts on completion; nothing is held up front. */
function chargeCredits(set: Set, credits: number) {
  set((s) => ({
    user: s.user ? { ...s.user, creditsUsed: s.user.creditsUsed + credits } : s.user,
  }))
}

export { FIGURE_STYLES }

/** Why a figure came back undrawn, in the person's words. */
const FIGURE_UNDRAWABLE = '이 도식은 그릴 수 없습니다. 단계를 줄여 다시 시도하세요.'
const FIGURE_UNRENDERED = '지금은 도식을 그릴 수 없습니다. 잠시 뒤 다시 시도하세요.'

/** Description → flowchart → PNG drawn with the .pptx export's shapes, kept with its source; undrawable figures refused. */
export async function drawFigure(
  sessionId: string,
  description: string,
  figure: string,
  model: string | undefined,
): Promise<ArtifactRow> {
  // The card writes 「이름표 언어: 영어」 into the request.
  const language = /이름표 언어\s*[:：]\s*영어|Label language\s*[:：]\s*English/i.test(description)
    ? 'en'
    : 'ko'
  try {
    const written = await sessionsApi.diagram(sessionId, { description, figure, model, language })
    if (!written.artifact) throw new Error(tr(FIGURE_UNRENDERED))
    return written.artifact
  } catch (err) {
    if (err instanceof ApiError && err.detail === 'diagram_not_drawable') throw new Error(tr(FIGURE_UNDRAWABLE))
    if (err instanceof ApiError && err.detail === 'diagram_unrendered') throw new Error(tr(FIGURE_UNRENDERED))
    throw err
  }
}

/** Collapses renewals: every request that met a lapsed token waits on the same one. */
let renewing: Promise<boolean> | null = null

/** Renews the access token mid-session; true when a fresh one is in hand. */
function renewSession(): Promise<boolean> {
  const { getState: get, setState: set } = useStore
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
      scheduleRefresh(session.expiresIn, () => void renewSession())
      return true
    } catch (err) {
      if (refusedRefresh(err)) endSession(set, true)
      else retryRefreshLater(() => void renewSession())
      return false
    } finally {
      renewing = null
    }
  })()
  return renewing
}

setSessionRenewer(renewSession)

/** What another tab said about signing in or out. */
function heard(signal: AuthSignal) {
  const { getState: get, setState: set } = useStore
  if (window.location.pathname.startsWith('/embed/')) return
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

if (typeof window !== 'undefined') {
  if (authChannel) {
    authChannel.onmessage = (event: MessageEvent<AuthSignal>) => heard(event.data)
  } else {
    window.addEventListener('storage', (event) => {
      if (event.key !== AUTH_SIGNAL_KEY || !event.newValue) return
      try {
        heard(JSON.parse(event.newValue) as AuthSignal)
      } catch {
        // Not a signal this build wrote.
      }
    })
  }
  // Timers sleep in a background tab or a closed laptop: renew on return, before the first request.
  const wake = () => {
    if (document.visibilityState !== 'visible') return
    if (!useStore.getState().authenticated || pendingRenewal) return
    if (tokenStale(60_000)) void renewSession()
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
