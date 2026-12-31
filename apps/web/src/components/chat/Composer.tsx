import {
  Ellipsis,
  ArrowUp,
  AudioLines,
  AtSign,
  Boxes,
  Check,
  FileText,
  FolderOpen,
  ChevronLeft,
  ChevronRight,
  Globe,
  ImagePlus,
  Mic,
  Music,
  Paperclip,
  Pencil,
  Plug,
  Loader2,
  Plus,
  ChevronDown,
  Sparkles,
  Square,
  Table2,
  TriangleAlert,
  X,
} from 'lucide-react'
import { Fragment, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import type { FileRow, FormKind, FormRole, OfficeKind, PrivacyDecision, WebSearchSetting } from '@/lib/api'
import { ApiError, fileUrl, filesApi, transcriptionsApi } from '@/lib/api'
import { VOICE_TONE, voiceFor, voicesOf } from '@/lib/voices'
import { DICTATION_MAX_MS, micFailure, startWavRecording, type WavRecorder } from '@/lib/wavRecorder'
import { FormRoleToggle, SavedFormChip, followable, formRoleOf } from '@/components/chat/FormChips'
import { FileBoxPicker } from '@/components/files/FileBoxPicker'
import { warmStudio } from '@/components/hwp/warmStudio'
import { errorCode, errorMessage, PrivacyDecisionError } from '@/lib/api'
import { refusedBeforeWrite, refusalSentence, startFailure, uploadFailure, withRetryWait } from '@/lib/failures'
import {
  agentDocumentNames, agentHandoffSurface, handoffSurface, NAMES_DOCX, NAMES_HWP, NAMES_PPTX,
  officeReportRequest, reportFileKind,
} from '@/lib/documentRequest'
import { DICTATION_EVENT, isMac } from '@/lib/shortcuts'
import { readStoredDraft, writeStoredDraft } from '@/lib/drafts'
import { FINDING_LABEL } from '@/lib/privacy'
import { usePhone } from '@/lib/useMediaQuery'
import { useNavigate } from 'react-router-dom'
import { agentStartKind, distinctAgents, kindMeta } from '@/lib/kinds'
import { Badge, Button, Dropdown, MenuItem, MenuLabel, MenuSeparator, Modal, Select } from '@/components/ui'
import { cn } from '@/lib/utils'
import { sessionView } from '@/lib/localOnly'
import { FIGURE_STYLES, modelDrawsFigure } from '@/lib/figureRoute'
import { composerKey, effectiveModelId } from '@/store/models'
import { ChatSendRecoveryError } from '@/store/turns'
import { useStore } from '@/store/useStore'
import { offersReasoning } from '@/lib/reasoning'
import type {
  ModelInfo, PrivacyAction, ReportOutput, SessionKind, Skill, SlidesOutput, WebSearchMode,
} from '@/types'
import { servedAspect, servedAspects } from '@/lib/aspects'
import { ContextGauge } from './ContextGauge'
import { ModelPicker } from './ModelPicker'
import { VoicePanel } from './VoicePanel'
import { setVoiceMode, useVoiceMode, voiceModeOn } from '@/lib/voiceSession'
import { useFileDrop, usePasteFiles } from '@/lib/useFileDrop'
import { useT } from '@/lib/useT'
import { askAboutEdits, hasOfficeEditor, LeaveCancelled } from '@/lib/officeGuard'
import { isListed } from '@/lib/listed'
import { runsOnServer } from '@/lib/serverSkills'
import { isWatching, mediaPreflight } from '@/lib/media'
import { isReading, ocrNote, useOcrProgress } from '@/lib/ocr'
import { ATTACH_ACCEPT, attachRefusal } from '@/lib/attachable'
import { isImeKey } from '@/lib/ime'
import { askedMedia } from '@/lib/mediaRequest'
import { useBlankDocument } from '@/lib/useBlankDocument'
import { useBlankSheet } from '@/lib/useBlankSheet'

/** Whether the conversation's last turn is a failed one the thread itself shows (box and retry). */
function threadHoldsFailedTurn(sessionId: string): boolean {
  const last = useStore.getState().sessions.find((c) => c.id === sessionId)?.messages.at(-1)
  return Boolean(last && (last.error || last.failure))
}

const GATEWAY_NOTICE =
  '응답이 지연되어 연결이 끊겼습니다. 답변이 계속 생성 중이면 완료 후 이 대화에 표시됩니다.'

/** The prompt box grows to this height, then scrolls. */
const COMPOSER_MAX_PX = 280
/** A press on the phone's mic held this long is push to talk; shorter is a tap. */
const HOLD_MS = 300
// Chip ×: a 24px target that keeps the chip's height.
const chipRemove = '-my-1 -mr-1 grid size-6 shrink-0 place-items-center rounded-control text-faint hover:text-fg'

const placeholders: Record<SessionKind, string> = {
  chat: '무엇이든 물어보세요',
  report: '보고서 주제와 포함할 절을 입력하세요',
  slides: '발표 주제와 시간을 입력하세요',
  image: '만들고 싶은 이미지를 설명하세요',
  av: '만들고 싶은 음성이나 음악을 설명하세요',
  sheet: '만들고 싶은 표와 계산을 설명하세요',
}

// Mirrors `imagegen.STYLE_CHOICES`. The first group is drawn by the picture model; the
// second is drawn as shapes or a chart (exact, editable text), not by the picture model.
const STYLE_GROUPS: { label?: string; options: string[] }[] = [
  { label: '이미지', options: ['자동', '사진', '일러스트', '인포그래픽', '수채화'] },
  { label: '정확한 도식', options: ['구조도', '흐름도', '개념도', '차트'] },
  { options: ['없음'] },
]
const STYLES = STYLE_GROUPS.flatMap((group) => group.options)
/** `없음` sends the prompt as written. */
const styleLabel = (style: string) => (style === '없음' ? '프롬프트 그대로' : style)
const LABELS: { id: 'auto' | 'ko' | 'en' | 'none'; label: string }[] = [
  { id: 'auto', label: '자동' },
  { id: 'ko', label: '한국어' },
  { id: 'en', label: '영어' },
  { id: 'none', label: '없음' },
]
const MAKER_LABEL = { image: '이미지 만들기', av: '오디오 만들기' } as const
const AUDIO_DURATIONS = [15, 30, 60, 120]
// Nothing serves sound effects.
const AUDIO_KINDS = ['narration', 'music'] as const
const AUDIO_KIND_LABEL: Record<(typeof AUDIO_KINDS)[number], string> = {
  narration: '내레이션',
  music: '음악',
}


type PendingPrivacy = {
  decision: PrivacyDecision
  sessionId: string | null
  text: string
  attachments: FileRow[]
  activatedSkillIds: string[]
  webSearch: WebSearchSetting
  restoreToken: number
}

const SOURCE_LABEL: Record<string, string> = {
  current_input: '현재 요청',
  conversation_history: '대화 기록',
  attachments: '첨부 파일',
  user_instructions: '개인 맞춤 설정',
  project_instructions: '프로젝트 지침',
  project_knowledge: '프로젝트 자료',
  memory: '메모리',
  agent: '에이전트 지침',
  skills: '스킬',
  tool_definitions: '도구 정의',
}

/** One option of a new document, picture or clip. */
function OptionGroup<T extends string | number>({
  label,
  value,
  options,
  groups,
  onChange,
  format,
  describe,
  laidOut,
}: {
  label: string
  value: T
  options: readonly T[]
  /** Headed sections in place of `options`, where laid out. */
  groups?: readonly { label?: string; options: readonly T[] }[]
  onChange: (v: T) => void
  format?: (v: T) => string
  /** A short line beside each choice, where laid out. */
  describe?: (v: T) => string | undefined
  /** Every choice in view, inside a menu; else a chip that opens them. */
  laidOut?: boolean
}) {
  if (laidOut) {
    return (
      <div role="group" aria-label={label} className="px-2 py-2">
        <p className="mb-2 text-sm font-medium text-muted">{label}</p>
        {(groups ?? [{ options }]).map((group, index) => (
        <Fragment key={group.label ?? index}>
        {/* The first section is what the heading already says. */}
        {index > 0 && group.label && <p className="mt-3 mb-2 text-xs text-faint">{format ? format(group.label as T) : group.label}</p>}
        <div className={cn('flex flex-wrap gap-2', index > 0 && !group.label && 'mt-2')}>
          {group.options.map((o) => (
            <button
              key={String(o)}
              type="button"
              role="menuitemradio"
              aria-checked={o === value}
              onClick={() => onChange(o)}
              className={cn(
                'rounded-full border px-3.5 py-1.5 text-base transition-colors',
                o === value ? 'border-accent bg-accent-soft font-medium text-accent' : 'border-line text-fg',
              )}
            >
              {format ? format(o) : String(o)}
              {describe?.(o) && <span className="ml-1.5 text-sm text-faint">{describe(o)}</span>}
            </button>
          ))}
        </div>
        </Fragment>
        ))}
      </div>
    )
  }
  return (
    <Dropdown
      trigger={({ open }) => (
        <button
          className={cn(
            'flex h-8 items-center gap-1.5 rounded-control border border-line px-2.5 text-sm transition-colors',
            open ? 'bg-elevated text-fg' : 'text-muted hover:bg-elevated hover:text-fg',
          )}
        >
          <span className="text-faint">{label}</span>
          <span className="font-medium">{format ? format(value) : value}</span>
        </button>
      )}
    >
      {options.map((o) => (
        <MenuItem key={String(o)} onClick={() => onChange(o)} checked={o === value}>
          {format ? format(o) : String(o)}
        </MenuItem>
      ))}
    </Dropdown>
  )
}

/** A report's or deck's file: a 한글 (the default) or Word file the report screen writes; a
 *  PowerPoint file the deck screen writes, each opened in its editor beside the chat. */
const OUTPUTS = {
  report: [
    { value: 'hwp', label: '한글' },
    { value: 'docx', label: 'Word' },
  ],
  slides: [{ value: 'pptx', label: 'PowerPoint' }],
} as const satisfies Record<'report' | 'slides', readonly { value: ReportOutput | SlidesOutput; label: string }[]>

/** What 「빈 문서로 시작」 says while its document opens. */
const OPENING_EDITOR = {
  hwp: '한글 편집기를 여는 중…',
  docx: 'Word 편집기를 여는 중…',
  pptx: 'PowerPoint 편집기를 여는 중…',
} as const satisfies Record<OfficeKind, string>

/** The 형식 chip of a new report or deck, as the picture options are chips; a picked file also
 *  offers 「빈 문서로 시작」. */
function OutputOptions({
  surface,
  shown,
  onPick,
  onBlank,
  opening,
  stage,
}: {
  surface: 'report' | 'slides'
  shown: ReportOutput | SlidesOutput
  onPick: (value: ReportOutput | SlidesOutput) => void
  onBlank?: (kind: OfficeKind) => void
  opening: OfficeKind | null
  /** What the opening is doing now (made the conversation, the document…). */
  stage?: string
}) {
  const t = useT()
  const file = shown === 'hwp' || shown === 'docx' || shown === 'pptx' ? shown : null
  // 한글 picked: its editor's files (tens of MB) start downloading now, not after the document is made
  useEffect(() => {
    if (file === 'hwp') void warmStudio()
  }, [file])
  const label = (value: ReportOutput | SlidesOutput) =>
    t(OUTPUTS[surface].find((option) => option.value === value)?.label ?? value)
  return (
    <>
      <OptionGroup<ReportOutput | SlidesOutput>
        label={t('형식')}
        value={shown}
        options={OUTPUTS[surface].map((option) => option.value)}
        onChange={onPick}
        format={label}
      />
      {file && onBlank && (
        <button
          type="button"
          onClick={() => onBlank(file)}
          disabled={opening !== null}
          aria-busy={opening === file}
          title={t('프롬프트 없이 편집기에서 빈 문서를 엽니다.')}
          className="flex h-8 items-center gap-1.5 rounded-control border border-line px-2.5 text-sm text-muted transition-colors hover:bg-elevated hover:text-fg disabled:opacity-60"
        >
          {opening === file ? <Loader2 size={13} className="animate-spin" /> : <FileText size={13} />}
          {opening === file ? t(OPENING_EDITOR[file]) : t('빈 문서로 시작')}
        </button>
      )}
      {file && opening === file && stage && (
        <span role="status" className="flex h-8 items-center text-xs text-muted" data-testid="blank-document-stage">
          {stage}
        </span>
      )}
    </>
  )
}

function ImageOptions({ model }: { model: ModelInfo | undefined }) {
  const t = useT()
  const { imageOptions, setImageOptions } = useStore()
  // Only the ratios this model can draw; the stored preference is kept.
  const offered = servedAspects(model)
  return (
    <>
      <OptionGroup
        laidOut
        label={t('비율')}
        value={servedAspect(imageOptions.aspect, model)}
        options={offered}
        onChange={(v) => setImageOptions({ aspect: v })}
      />
      <OptionGroup
        laidOut
        label={t('스타일')}
        value={imageOptions.style}
        options={STYLES}
        groups={STYLE_GROUPS}
        onChange={(v) => setImageOptions({ style: v })}
        format={(v) => t(styleLabel(v))}
      />
      <OptionGroup
        laidOut
        label={t('텍스트')}
        value={imageOptions.labels}
        options={LABELS.map((row) => row.id)}
        onChange={(v) => setImageOptions({ labels: v })}
        format={(v) => t(LABELS.find((row) => row.id === v)?.label ?? v)}
      />
    </>
  )
}

/** Audio options. */
function AvOptions() {
  const t = useT()
  const { avOptions, setAvOptions, models, modelByKind } = useStore()
  const avModel = models.find((m) => m.id === modelByKind.av)
  return (
    <>
      <OptionGroup
        laidOut
        label={t('유형')}
        value={avOptions.audioKind}
        options={AUDIO_KINDS}
        onChange={(v) => setAvOptions({ audioKind: v })}
        format={(v) => t(AUDIO_KIND_LABEL[v])}
      />
      {avOptions.audioKind === 'narration' && (
        <OptionGroup
        laidOut
          label={t('목소리')}
          value={voiceFor(avModel, avOptions.voice)}
          options={voicesOf(avModel)}
          onChange={(v) => setAvOptions({ voice: v })}
          describe={(v) => (VOICE_TONE[v] ? t(VOICE_TONE[v]) : undefined)}
        />
      )}
      <OptionGroup
        laidOut
        label={t('길이')}
        value={avOptions.durationSec}
        options={AUDIO_DURATIONS}
        onChange={(v) => setAvOptions({ durationSec: v })}
        format={(v) => t.n('{n}초', v)}
      />
    </>
  )
}

/** What the 「+」 menu shows: its list, or one tool's own choices in its place. */
type PlusView = 'main' | 'more' | 'skills' | 'web' | 'connectors' | 'agents'

/** A row of the 「+」 menu; `submenu` rows open their tool's choices in place. */
function ToolItem({
  icon,
  children,
  hint,
  label,
  submenu,
  back,
  disabled,
  onClick,
}: {
  icon: ReactNode
  children: ReactNode
  hint?: ReactNode
  label?: string
  submenu?: boolean
  /** The 뒤로 row, which focus skips when a submenu opens. */
  back?: boolean
  disabled?: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      role="menuitem"
      aria-label={label}
      aria-haspopup={submenu ? 'menu' : undefined}
      data-back={back ? '' : undefined}
      disabled={disabled}
      onClick={onClick}
      className="flex w-full items-center gap-2.5 rounded-control px-2.5 py-1.5 text-left text-base text-fg transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-55 phone:py-2"
    >
      <span className="shrink-0 text-muted">{icon}</span>
      <span className="min-w-0 flex-1 truncate">{children}</span>
      {hint && <span className="max-w-[45%] shrink-0 truncate text-sm text-faint">{hint}</span>}
      {submenu && <ChevronRight size={14} className="shrink-0 text-faint" />}
    </button>
  )
}

// State carried across the session-creating remount; read once, then cleared.
type ComposerSnapshot = {
  sessionId: string
  value: string
  attachments: FileRow[]
  activatedSkillIds: string[]
  webSearchMode: WebSearchMode
  pasted: string[]
  formRoles: Record<string, FormRole>
}
let carriedComposer: ComposerSnapshot | null = null
// Editing a past question must not replace the ordinary draft of its conversation.
const editBackups = new Map<string, ComposerSnapshot>()

// Unsent text by session id (or `new:<kind>`), mirrored to per-account storage; memory alone when storage is unavailable.
const drafts = new Map<string, string>()
const draftKeyFor = composerKey
const draftStore = {
  /** Memory first; one storage read per key, misses cached as '' so list renders stay cheap. */
  get(key: string): string | undefined {
    if (drafts.has(key)) return drafts.get(key) || undefined
    const saved = readStoredDraft(useStore.getState().user?.id, key) ?? ''
    drafts.set(key, saved)
    return saved || undefined
  },
  set(key: string, value: string) {
    drafts.set(key, value)
    writeStoredDraft(useStore.getState().user?.id, key, value)
  },
  /** Drops the memory copy; storage is keyed by account, so another account never sees it. */
  clear() {
    drafts.clear()
  },
}

/** What else an unsent message holds, by draft key; the text itself is in `draftStore`. */
type ParkedExtras = Pick<ComposerSnapshot, 'attachments' | 'pasted' | 'formRoles' | 'webSearchMode'>
const parkedExtras = new Map<string, ParkedExtras>()

/** A conversation's web search choice, kept in this browser: 「끔」 must not lapse unseen. */
const searchModeKey = (sessionId: string) => `kchat:web-search:${sessionId}`
function savedSearchMode(sessionId: string | null): WebSearchMode {
  try {
    const saved = sessionId && localStorage.getItem(searchModeKey(sessionId))
    return saved === 'on' || saved === 'off' ? saved : 'auto'
  } catch {
    return 'auto'
  }
}
function saveSearchMode(sessionId: string, mode: WebSearchMode) {
  try {
    if (mode === 'auto') localStorage.removeItem(searchModeKey(sessionId))
    else localStorage.setItem(searchModeKey(sessionId), mode)
  } catch {
    // storage unavailable: kept in memory only
  }
}

/** The new-conversation box moved into a conversation: nothing of it stays behind. */
function emptyStart(kind: SessionKind) {
  const key = draftKeyFor(null, kind)
  draftStore.set(key, '')
  parkedExtras.delete(key)
}

// These module caches survive remounts, but must never survive an account change.
useStore.subscribe((state, previous) => {
  if (state.accountEpoch === previous.accountEpoch && state.user?.id === previous.user?.id) return
  carriedComposer = null
  editBackups.clear()
  draftStore.clear()
  parkedExtras.clear()
})

/** A paste longer than this folds into a chip. */
const PASTE_FOLD = 2000
/** What one message may hold (the API's own limit), and where the counter appears. */
const MESSAGE_LIMIT = 200_000
const MESSAGE_WARN = 150_000
const ATTACH_EVENT = 'kloudchat:attach-to-session'

/** Upload finished after its composer moved on: joins that conversation's carried state or live composer. */
function attachLate(sessionId: string, row: FileRow) {
  if (carriedComposer?.sessionId === sessionId) {
    carriedComposer = { ...carriedComposer, attachments: [...carriedComposer.attachments, row] }
    return
  }
  window.dispatchEvent(new CustomEvent(ATTACH_EVENT, { detail: { sessionId, row } }))
}

/** Uploads still on their way to a conversation a composer has moved to, by session id. */
const lateUploads = new Map<string, number>()
/** Names of those uploads that failed before that conversation's composer could say so. */
const lateFailures = new Map<string, string[]>()
const LATE_UPLOADS_EVENT = 'kloudchat:late-uploads'

function countLateUpload(sessionId: string, delta: 1 | -1) {
  const next = (lateUploads.get(sessionId) ?? 0) + delta
  if (next > 0) lateUploads.set(sessionId, next)
  else lateUploads.delete(sessionId)
  window.dispatchEvent(new CustomEvent(LATE_UPLOADS_EVENT))
}

function failLate(sessionId: string, name: string) {
  lateFailures.set(sessionId, [...(lateFailures.get(sessionId) ?? []), name])
  window.dispatchEvent(new CustomEvent(LATE_UPLOADS_EVENT))
}

export function hasUnsentDraft(sessionId: string) {
  const extras = parkedExtras.get(sessionId)
  return !!draftStore.get(sessionId)?.trim() || !!extras?.attachments.length || !!extras?.pasted.length
}

export function Composer({
  sessionId,
  kind,
  projectId,
  autoFocus,
  output: outputProp,
  onDetectOutput,
  onPickOutput: onPickOutputProp,
  onBlankDocument: onBlankProp,
  openingDocument: openingProp = null,
  openingStage: openingStageProp,
  startMaking,
}: {
  sessionId: string | null
  kind: SessionKind
  projectId?: string | null
  autoFocus?: boolean
  /** A new report's or deck's file picked in the 형식 chip; wins over the request. */
  output?: ReportOutput | SlidesOutput | null
  /** The file the typed request names (「한글 문서로」, 「PowerPoint로」), for that pick's default. */
  onDetectOutput?: (detected: ReportOutput | SlidesOutput | null) => void
  /** The person's pick in the 형식 chip; left out, the composer keeps the pick itself (an
   *  empty report or deck session shows the same chips as the home screen). */
  onPickOutput?: (value: ReportOutput | SlidesOutput) => void
  /** 「빈 문서로 시작」 beside a picked file: that file blank in its editor beside a chat. */
  onBlankDocument?: (kind: OfficeKind) => void
  openingDocument?: OfficeKind | null
  /** What the blank document's opening is doing now. */
  openingStage?: string
  /** Opens a chat with a maker on (/new/image, /new/av). */
  startMaking?: 'image' | 'av'
}) {
  const t = useT()
  // The 형식 pick and 「빈 문서로 시작」: the home screen's when it passes them, else our own.
  const storedPick = useStore((s) => (kind === 'report' || kind === 'slides' ? s.outputPick[kind] : null))
  const setOutputPick = useStore((s) => s.setOutputPick)
  const output = onPickOutputProp ? (outputProp ?? null) : storedPick
  const onPickOutput =
    onPickOutputProp ??
    ((value: ReportOutput | SlidesOutput) => {
      if (kind === 'report' || kind === 'slides') setOutputPick(kind, value)
    })
  const ownBlank = useBlankDocument(projectId)
  const blankSheet = useBlankSheet(projectId)
  const chatEnabled = useStore((s) => s.enabledKinds.includes('chat'))
  const onBlankDocument = onBlankProp ?? (chatEnabled ? (file: OfficeKind) => void ownBlank.start(file) : undefined)
  const openingDocument = onBlankProp ? openingProp : ownBlank.opening
  const openingStage = onBlankProp ? openingStageProp : ownBlank.stage
  /** In a chat: the next message makes a picture or audio instead of asking the model. One message
   *  only, since each costs credits. */
  const [picked, setMaking] = useState<'image' | 'av' | null>(startMaking ?? null)
  const enabledKinds = useStore((s) => s.enabledKinds)
  const makers = kind === 'chat' ? (['image', 'av'] as const).filter((k) => enabledKinds.includes(k)) : []
  const messageEdit = useStore((s) => s.messageEdit)
  const accountEpoch = useStore((s) => s.accountEpoch)
  const clearMessageEdit = useStore((s) => s.clearMessageEdit)
  const setMessageEditBusy = useStore((s) => s.setMessageEditBusy)
  const forkBeforeMessage = useStore((s) => s.forkBeforeMessage)
  const editing = kind === 'chat' && messageEdit?.sessionId === sessionId ? messageEdit : null
  const making = picked && makers.includes(picked) && !editing ? picked : null
  /** What this message makes: the maker picked in a chat, else the conversation's kind. */
  const turnKind: SessionKind = making ?? kind
  const isMedia = turnKind === 'image' || turnKind === 'av'
  const canWebSearch = turnKind === 'chat' || turnKind === 'report' || turnKind === 'slides'
  const editContext = useRef<{
    sessionId: string; messageId: string; sourceAttachmentIds: string[]
    forkId?: string; files?: FileRow[]; attachmentIdMap?: Record<string, string>
  } | null>(null)
  const editSending = useRef(false)
  const composing = useRef(false)
  const [editPending, setEditPending] = useState(false)
  const draftKey = draftKeyFor(sessionId, kind)
  const [value, setValue] = useState(() => draftStore.get(draftKey) ?? '')
  const liveValue = useRef(value)
  liveValue.current = value
  const draftKeyRef = useRef(draftKey)
  useEffect(() => {
    if (draftKeyRef.current !== draftKey) {
      // The session changed under a mounted composer; load its own draft.
      draftKeyRef.current = draftKey
      const own = draftStore.get(draftKey) ?? ''
      liveValue.current = own
      setValue(own)
      return
    }
    if (!editing && editContext.current?.sessionId !== draftKey) draftStore.set(draftKey, value)
  }, [draftKey, value, editing])
  const restoreSequence = useRef(0)
  const activeRestoreToken = useRef<number | null>(null)

  // A hand-off addressed to another composer (the one a navigation is opening) waits for it.
  const draft = useStore((s) => (s.draftTo === null || s.draftTo === draftKey ? s.draft : ''))
  const setDraft = useStore((s) => s.setDraft)
  // Appended gallery sentence is selected for one-keystroke removal; applied after commit.
  const pendingSelection = useRef<[number, number] | null>(null)
  useEffect(() => {
    // Taken once: StrictMode replays a mount's effects with the render's (already consumed) value.
    if (!draft || useStore.getState().draft !== draft) return
    activeRestoreToken.current = null
    const kept = liveValue.current.replace(/\s*$/, '')
    const next = kept ? `${kept}\n\n${draft}` : draft
    liveValue.current = next
    setValue(next)
    setDraft('')
    ref.current?.focus()
    // Empty box: caret to the end. Set in the layout effect; the controlled commit collapses an earlier selection.
    pendingSelection.current = [kept ? next.length - draft.length : next.length, next.length]
  }, [draft, setDraft])
  useLayoutEffect(() => {
    const range = pendingSelection.current
    if (!range) return
    pendingSelection.current = null
    ref.current?.setSelectionRange(range[0], range[1])
  }, [value])
  const [attachments, setAttachments] = useState<FileRow[]>([])
  // 양식: the role picked on an attachment's chip (else the file's own verdict decides)
  const [formRoles, setFormRoles] = useState<Record<string, FormRole>>({})
  const liveFormRoles = useRef(formRoles)
  liveFormRoles.current = formRoles
  const rolesFor = (files: FileRow[]) => {
    const picked = Object.fromEntries(files.flatMap((file) =>
      liveFormRoles.current[file.id] ? [[file.id, liveFormRoles.current[file.id]]] : []))
    return Object.keys(picked).length ? picked as Record<string, FormRole> : undefined
  }
  // the saved (project) form taken off or put back here; null: as the conversation has it
  const [savedFormsOff, setSavedFormsOff] = useState<FormKind[] | null>(null)
  useEffect(() => setSavedFormsOff(null), [sessionId])
  const liveAttachments = useRef(attachments)
  const liveSessionId = useRef(sessionId)
  liveSessionId.current = sessionId
  const composerMounted = useRef(true)
  useEffect(() => {
    composerMounted.current = true
    return () => { composerMounted.current = false }
  }, [])
  useEffect(() => {
    const late = (event: Event) => {
      const { sessionId: target, row } = (event as CustomEvent<{ sessionId: string; row: FileRow }>).detail
      if (target !== liveSessionId.current) return
      setAttachments((current) => {
        if (current.some((file) => file.id === row.id)) return current
        const next = [...current, row]
        liveAttachments.current = next
        return next
      })
    }
    window.addEventListener(ATTACH_EVENT, late)
    return () => window.removeEventListener(ATTACH_EVENT, late)
  }, [])
  /** The conversation an agent pick opened or is opening; files picked meanwhile go to it. */
  const agentStart = useRef<Promise<string> | null>(null)
  // A scanned attachment is read in the background; its chip follows the pages.
  useOcrProgress(attachments, (row) =>
    setAttachments((current) => {
      const next = current.map((item) => (item.id === row.id ? row : item))
      liveAttachments.current = next
      return next
    }),
  )
  liveAttachments.current = attachments
  const [pendingPrivacy, setPendingPrivacy] = useState<PendingPrivacy | null>(null)
  /** Long pastes held as chips; they join the message on send. */
  const [pasted, setPasted] = useState<string[]>([])
  const livePasted = useRef(pasted)
  livePasted.current = pasted
  const [reusableSessionId, setReusableSessionId] = useState<string | null>(null)
  const [privacyRetrying, setPrivacyRetrying] = useState(false)
  // The safe model picked on the privacy card, for that card's decision only.
  const [safeChoice, setSafeChoice] = useState<{ token: string; id: string } | null>(null)
  const safePick =
    pendingPrivacy && safeChoice?.token === pendingPrivacy.decision.decisionToken ? safeChoice.id : undefined
  const [modelSelectionPending, setModelSelectionPending] = useState(false)
  const [chatError, setChatError] = useState<string | null>(null)
  // A file put on the composer from elsewhere (an artifact reused as material); taken once.
  const pendingAttachment = useStore((s) =>
    s.pendingAttachmentTo === null || s.pendingAttachmentTo === draftKey ? s.pendingAttachment : null)
  const [fileBoxOpen, setFileBoxOpen] = useState(false)
  // A phone opens 「+」 as a bottom sheet.
  const phone = usePhone()
  const [plusOpen, setPlusOpen] = useState(false)
  const [plusView, setPlusView] = useState<PlusView>('main')
  const [skillQuery, setSkillQuery] = useState('')
  const plusViewRef = useRef<HTMLDivElement>(null)
  // A submenu replaces the list it was opened from; focus moves into it.
  useEffect(() => {
    if (!plusOpen) return
    const frame = requestAnimationFrame(() => {
      const root = plusViewRef.current
      const target = plusView === 'skills'
        ? root?.querySelector<HTMLElement>('input')
        : root?.querySelector<HTMLElement>('button:not(:disabled):not([data-back])')
      target?.focus()
    })
    return () => cancelAnimationFrame(frame)
    // Only a view change moves focus.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plusView])
  const handOff = useStore((s) => s.handOff)
  const setPendingAttachment = useStore((s) => s.setPendingAttachment)
  const composerRestore = useStore((s) => s.composerRestore)
  const setComposerRestore = useStore((s) => s.setComposerRestore)
  /** Refused-turn restoration without overwriting newer input. */
  useEffect(() => {
    if (!composerRestore || composerRestore.sessionId !== sessionId) return
    setComposerRestore(null)
    if (composerRestore.making && kind === 'chat') setMaking(composerRestore.making)
    if (composerRestore.error) setChatError(composerRestore.error)
    // Skills persist after a send, so they are not newer input.
    if (liveValue.current || liveAttachments.current.length > 0) {
      return
    }
    activeRestoreToken.current = null
    // Skills picked while the request was out are kept alongside the restored ones.
    const skills = [
      ...liveActivatedSkillIds.current,
      ...composerRestore.activatedSkillIds.filter((id) => !liveActivatedSkillIds.current.includes(id)),
    ]
    liveValue.current = composerRestore.value
    liveAttachments.current = composerRestore.attachments
    liveActivatedSkillIds.current = skills
    setValue(composerRestore.value)
    setAttachments(composerRestore.attachments)
    setActivatedSkillIds(skills)
    requestAnimationFrame(() => ref.current?.focus())
  }, [composerRestore, sessionId, kind, setComposerRestore])

  // Counted: a second pick may finish while the first is still going up.
  const [uploads, setUploads] = useState(0)
  const ownUploading = uploads > 0
  const setUploading = (on: boolean) => setUploads((n) => Math.max(0, n + (on ? 1 : -1)))
  /** The file going up now, bytes the server holds of it (audio/video goes in pieces). */
  const [uploadProgress, setUploadProgress] = useState<{ name: string; sent: number; total: number } | null>(null)
  /** What reading a long video picked now will take, shown while it goes up. */
  const [mediaNotes, setMediaNotes] = useState<string[]>([])
  /** Names of files whose upload failed, shown until the next upload attempt. */
  const [uploadFailed, setUploadFailed] = useState<string[]>([])
  // File picked while an agent's conversation opened: uploaded by the picking composer; shown here with its failure.
  const [carriedUploads, setCarriedUploads] = useState(() => (sessionId ? lateUploads.get(sessionId) ?? 0 : 0))
  useEffect(() => {
    const sync = () => {
      if (!sessionId) return setCarriedUploads(0)
      setCarriedUploads(lateUploads.get(sessionId) ?? 0)
      const failed = lateFailures.get(sessionId)
      if (failed?.length) {
        lateFailures.delete(sessionId)
        setUploadFailed((current) => [...current, ...failed])
      }
    }
    sync()
    window.addEventListener(LATE_UPLOADS_EVENT, sync)
    return () => window.removeEventListener(LATE_UPLOADS_EVENT, sync)
  }, [sessionId])
  const uploading = ownUploading || carriedUploads > 0
  const fileInput = useRef<HTMLInputElement>(null)
  // Dictation via the deployment's Whisper only, never the browser's recognizer; recording not kept.
  const dictationEnabled = useStore((s) => s.dictationEnabled)
  const [recording, setRecording] = useState(false)
  const [transcribing, setTranscribing] = useState(false)
  const recorder = useRef<WavRecorder | null>(null)
  /** A microphone being opened; no longer wanted once the page or the key is let go. */
  const micOpening = useRef<{ wanted: boolean } | null>(null)
  const dropMic = () => {
    if (micOpening.current) micOpening.current.wanted = false
    recorder.current?.cancel()
    recorder.current = null
  }
  const canRecord =
    dictationEnabled && typeof AudioContext !== 'undefined' && Boolean(navigator.mediaDevices)
  const stopRecording = async (): Promise<string> => {
    const active = recorder.current
    if (!active) return ''
    recorder.current = null
    setRecording(false)
    setTranscribing(true)
    try {
      const blob = await active.stop()
      // 16 kHz 16-bit mono = 32,000 bytes/s; under 0.3 s is a key tap, not speech.
      if (blob.size <= 44 + 32_000 * 0.3) return ''
      // The last answer primes Whisper's vocabulary; no language is pinned.
      const lastAnswer = [...(session?.messages ?? [])]
        .reverse()
        .find((m) => m.role === 'assistant' && m.content?.trim())
      const { text } = await transcriptionsApi.transcribe(blob, 'speech.wav', {
        prompt: lastAnswer?.content.replace(/\s+/g, ' ').slice(-120),
      })
      if (text) {
        setValue((v) => (v.trim() ? `${v.replace(/\s+$/, '')} ${text}` : text))
        requestAnimationFrame(() => ref.current?.focus())
      }
      return text ?? ''
    } catch (err) {
      // 422: the recording was quiet (nothing said), not a failure of the speech server
      setChatError(
        err instanceof ApiError && err.status === 422
          ? t('음성이 인식되지 않았습니다. 마이크 가까이에서 다시 말하세요.')
          : errorMessage(err, t('음성을 텍스트로 변환하지 못했습니다. 잠시 뒤 다시 시도하세요.')),
      )
      return ''
    } finally {
      setTranscribing(false)
    }
  }
  const stopRecordingRef = useRef(stopRecording)
  stopRecordingRef.current = stopRecording
  const startRecording = async () => {
    // The voice conversation has the microphone; two at once would fight over it.
    if (voiceModeOn() || recorder.current || micOpening.current) return
    setChatError(null)
    const opening = { wanted: true }
    micOpening.current = opening
    try {
      const opened = await startWavRecording({
        maxMs: DICTATION_MAX_MS,
        // Out of time: what was said so far is written out, as if the button were pressed.
        onLimit: () => void stopRecordingRef.current(),
      })
      if (!opening.wanted) {
        // the page was left, or the key let go, while the permission was asked
        opened.cancel()
        return
      }
      recorder.current = opened
      setRecording(true)
    } catch (err) {
      if (!opening.wanted) return
      const why = micFailure(err)
      setChatError(
        why === 'missing'
          ? t('마이크를 찾지 못했습니다. 마이크가 연결되어 있는지 확인하세요.')
          : why === 'failed'
            ? t('마이크를 켜지 못했습니다. 잠시 뒤 다시 시도하세요.')
            : t('마이크를 사용할 수 없습니다. 브라우저의 마이크 권한을 확인하세요.'),
      )
    } finally {
      if (micOpening.current === opening) micOpening.current = null
    }
  }
  // Leaving the page mid-recording lets the microphone go.
  useEffect(
    () => dropMic,
    // refs only
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  )
  // Push to talk (환경설정): hold space in an empty box, release to fill the box, never send.
  const spaceToTalk = useStore((s) => s.user?.preferences.spaceToTalk === true)
  const pushToTalk = useRef(false)
  const holdToTalk = (e: { key: string; repeat: boolean; preventDefault: () => void }) => {
    if (e.key !== ' ' || !spaceToTalk || !canRecord || busy || transcribing) return false
    if (liveValue.current.trim()) return false
    e.preventDefault()
    if (e.repeat || recorder.current) return true
    pushToTalk.current = true
    void startRecording()
    return true
  }
  const releaseToTalk = (e: { key: string; preventDefault: () => void }) => {
    if (e.key !== ' ' || !pushToTalk.current) return false
    e.preventDefault()
    pushToTalk.current = false
    if (!recorder.current && micOpening.current) micOpening.current.wanted = false
    void stopRecording()
    return true
  }
  // The phone's space bar: the mic in the send button's place. Held, it records until let go and fills the
  // box (never sends); a tap starts a recording that a second tap ends.
  const [holding, setHolding] = useState(false)
  const press = useRef<{ opening: Promise<void> | null; held: boolean; stopOnUp: boolean;
    timer: ReturnType<typeof setTimeout> | null }>({ opening: null, held: false, stopOnUp: false, timer: null })
  const pressMic = () => {
    if (transcribing) return
    const current = press.current
    // Already listening (or opening): this press ends it.
    if (recorder.current || current.opening) {
      current.stopOnUp = true
      return
    }
    current.stopOnUp = false
    current.held = false
    const opening = startRecording().finally(() => {
      if (current.opening === opening) current.opening = null
    })
    current.opening = opening
    // Held past a tap: let go to finish.
    current.timer = setTimeout(() => {
      current.timer = null
      current.held = true
      setHolding(true)
    }, HOLD_MS)
  }
  const releaseMic = () => {
    const current = press.current
    if (current.timer) clearTimeout(current.timer)
    current.timer = null
    setHolding(false)
    if (!current.stopOnUp && !current.held) return
    current.stopOnUp = false
    current.held = false
    // Let go before the microphone opened (the permission prompt): finish once it has.
    void (current.opening ?? Promise.resolve()).then(() => stopRecordingRef.current())
  }
  // Cmd/Ctrl+Shift+M toggles the mic; unlike push-to-talk it waits for send.
  useEffect(() => {
    if (!canRecord) return
    const toggle = () => {
      if (transcribing) return
      pushToTalk.current = false
      void (recorder.current ? stopRecording() : startRecording())
    }
    window.addEventListener(DICTATION_EVENT, toggle)
    return () => window.removeEventListener(DICTATION_EVENT, toggle)
  })
  // 자동 (default): tools offered, server decides; 켬 searches every turn; 끔 offers none. `searchBlocked` overrides.
  const [webSearchMode, setWebSearchMode] = useState<WebSearchMode>('auto')
  const webSearch = webSearchMode !== 'off'
  const webSearchModeLabels: Record<WebSearchMode, string> = { auto: t('자동'), on: t('항상'), off: t('끔') }
  const webSearchModeLabel = webSearchModeLabels[webSearchMode]
  const [activatedSkillIds, setActivatedSkillIds] = useState<string[]>([])
  const liveActivatedSkillIds = useRef(activatedSkillIds)
  liveActivatedSkillIds.current = activatedSkillIds
  const liveWebSearchMode = useRef(webSearchMode)
  liveWebSearchMode.current = webSearchMode
  // Live refs: `onSession` callbacks fire after the arming render.
  const heldComposer = (id: string) => ({
    sessionId: id,
    value: liveValue.current,
    attachments: liveAttachments.current,
    activatedSkillIds: liveActivatedSkillIds.current,
    webSearchMode: liveWebSearchMode.current,
    pasted: livePasted.current,
    formRoles: liveFormRoles.current,
  })
  const restoreComposer = (held: ComposerSnapshot) => {
    liveValue.current = held.value
    liveAttachments.current = held.attachments
    liveActivatedSkillIds.current = held.activatedSkillIds
    setValue(held.value)
    setAttachments(held.attachments)
    setActivatedSkillIds(held.activatedSkillIds)
    setWebSearchMode(held.webSearchMode)
    livePasted.current = held.pasted
    setPasted(held.pasted)
    setFormRoles(held.formRoles)
    draftStore.set(held.sessionId, held.value)
  }
  // Per-turn state resets when the surface or session changes; the typed sentence stays.
  const initializedScope = useRef<{ sessionId: string | null; kind: SessionKind } | null>(null)
  const initializedAccount = useRef(accountEpoch)
  useEffect(() => {
    if (initializedAccount.current !== accountEpoch) {
      initializedAccount.current = accountEpoch
      editContext.current = null
      editSending.current = false
      setEditPending(false)
      setPendingPrivacy(null)
      setReusableSessionId(null)
      activeRestoreToken.current = null
      liveValue.current = ''
      setValue('')
      initializedScope.current = null
    }
    // StrictMode replays setup; a consumed handoff must not become a reset.
    const previous = initializedScope.current
    if (previous?.sessionId === sessionId && previous.kind === kind) return
    initializedScope.current = { sessionId, kind }
    const backup = sessionId ? editBackups.get(sessionId) : undefined
    if (backup && messageEdit?.sessionId !== sessionId) {
      editBackups.delete(sessionId!)
      restoreComposer(backup)
      return
    }
    if (sessionId && carriedComposer?.sessionId === sessionId) {
      // Only non-empty fields: the composer was cleared before the session existed, and a refusal may already have restored the draft.
      const held = carriedComposer
      carriedComposer = null
      if (held.value) {
        liveValue.current = held.value
        setValue(held.value)
      }
      if (held.attachments.length) {
        liveAttachments.current = held.attachments
        setAttachments(held.attachments)
      }
      if (held.activatedSkillIds.length) {
        liveActivatedSkillIds.current = held.activatedSkillIds
        setActivatedSkillIds(held.activatedSkillIds)
      }
      livePasted.current = held.pasted
      setPasted(held.pasted)
      setFormRoles(held.formRoles)
      setWebSearchMode(held.webSearchMode)
      return
    }
    const parked = parkedExtras.get(composerKey(sessionId, kind))
    livePasted.current = parked?.pasted ?? []
    setPasted(livePasted.current)
    setFormRoles(parked?.formRoles ?? {})
    // Standing skills return with the conversation; read once, later changes hydrated below.
    const standing = sessionId
      ? useStore.getState().sessions.find((c) => c.id === sessionId)?.skillIds ?? []
      : []
    liveActivatedSkillIds.current = standing
    setActivatedSkillIds(standing)
    liveAttachments.current = parked?.attachments ?? []
    setAttachments(liveAttachments.current)
    // A new conversation starts at 자동 unless it is one left half-written.
    const leftHalfWritten = !!parked && (parked.attachments.length > 0 || parked.pasted.length > 0 ||
      !!draftStore.get(composerKey(sessionId, kind))?.trim())
    setWebSearchMode(
      sessionId || leftHalfWritten ? parked?.webSearchMode ?? savedSearchMode(sessionId) : 'auto')
  }, [sessionId, kind, messageEdit?.sessionId, accountEpoch])
  // After the reset above, so a changed scope is skipped once: these are still the last one's.
  const parkedKey = useRef<string | null>(null)
  useEffect(() => {
    if (parkedKey.current !== draftKey) {
      parkedKey.current = draftKey
      return
    }
    if (editing || editContext.current?.sessionId === draftKey) return
    parkedExtras.set(draftKey, { attachments, pasted, formRoles, webSearchMode })
    if (sessionId) saveSearchMode(sessionId, webSearchMode)
  }, [draftKey, sessionId, editing, attachments, pasted, formRoles, webSearchMode])
  // Declared after the scope reset above: effects run in order, so a hand-off arriving with a
  // navigation is taken after the new scope's reset, not wiped by it.
  useEffect(() => {
    if (!pendingAttachment) return
    // Media surfaces take no attachments; drop it rather than leave it for the next chat turn.
    if (isMedia && !making) {
      setPendingAttachment(null)
      return
    }
    activeRestoreToken.current = null
    setAttachments((current) => {
      const next = current.some((f) => f.id === pendingAttachment.id)
        ? current
        : [...current, pendingAttachment]
      liveAttachments.current = next
      return next
    })
    setPendingAttachment(null)
  }, [isMedia, making, pendingAttachment, setPendingAttachment])
  // Session row may arrive after mount: its skills fill an empty picker once, never overriding a live choice.
  const standingSkillIds = useStore((s) =>
    sessionId ? s.sessions.find((c) => c.id === sessionId)?.skillIds : undefined,
  )
  useEffect(() => {
    if (!standingSkillIds?.length || liveActivatedSkillIds.current.length || editing) return
    liveActivatedSkillIds.current = standingSkillIds
    setActivatedSkillIds(standingSkillIds)
  }, [standingSkillIds, editing])
  const ref = useRef<HTMLTextAreaElement>(null)
  const navigate = useNavigate()
  const {
    send,
    stopStreaming,
    running,
    setNotice,
    skills,
    availableTools,
    sessions,
    projects,
    agents,
    connectors,
    toggleConnector,
    models,
    modelByKind,
    imageOptions,
    avOptions,
    uploadFile,
    newSession,
    setSessionSkills,
    setSessionReasoning,
    reasoningPick,
    setReasoningPick,
    skillStore,
    skillStoreLoaded,
    loadSkillStore,
    installSkill,
    generateImages,
    generateAudio,
    mediaError,
    clearMediaError,
    user,
    imageEdit,
    setImageEdit,
    editImage,
  } = useStore()

  const project = projects.find((p) => p.id === projectId)
  const effectiveSessionId = sessionId ?? reusableSessionId
  // 「이미지 수정」 put a picture here: the next send changes it (`editImage`)
  const editSource = imageEdit && sessionId && imageEdit.sessionId === sessionId && !editing ? imageEdit : null
  useEffect(() => {
    if (editSource) ref.current?.focus()
  }, [editSource])
  const session = sessions.find((candidate) => candidate.id === effectiveSessionId)
  // Nothing sent yet and no agent: on a picture or av surface what is picked here is the person's
  // start for it too; a chat, report or slides pick stays with its conversation.
  const startPick = !session
    ? !sessionId
    : !session.agentId && session.messages.length === 0 && !session.messageCount
  // Nothing sent yet (the home screen, /new/:kind, a project's start, any empty session):
  // the same 형식 chips and first-send options as the home screen.
  const opened = sessionId ? sessions.find((candidate) => candidate.id === sessionId) : undefined
  const fresh =
    !sessionId ||
    (!!opened && opened.messages.length === 0 && (opened.messageCount ?? 0) === 0 && !opened.pending &&
      !opened.artifactId)
  // the file the request names, shown as the pick's default until one is picked
  const detectedOutput: ReportOutput | SlidesOutput | null = !fresh ? null
    : kind === 'report' ? reportFileKind(value)
      : kind === 'slides' && NAMES_PPTX.test(value) ? 'pptx' : null
  useEffect(() => {
    onDetectOutput?.(detectedOutput)
  }, [detectedOutput, onDetectOutput])
  // A new report or deck picks the file it is made as.
  const outputSurface = fresh && (kind === 'report' || kind === 'slides') ? kind : null
  // A generation awaiting an answer or approval (document surfaces only).
  const pending = session?.pending ?? null
  const sessionAgent = agents.find((agent) => agent.id === session?.agentId)
  // An attached form makes the document that kind of file, written on it: a deck a
  // PowerPoint file, a report a Word or 한글 file.
  const formKinds: FormKind[] = kind === 'slides' ? ['pptx'] : kind === 'sheet' ? ['xlsx'] : kind === 'report' ? ['docx', 'hwpx'] : []
  const attachedForm = attachments.find((file) =>
    followable(file) && formKinds.includes(file.form?.kind as FormKind) &&
    formRoleOf(file, formRoles[file.id]) === 'form')
  const formOutput = attachedForm
    ? ({ pptx: 'pptx', docx: 'docx', hwpx: 'hwp', xlsx: null } as const)[attachedForm.form!.kind as FormKind]
    : null
  // The saved form the document follows: a deck's always, a report's when it is a Word or 한글 file.
  const reportFile = kind === 'report' ? formOutput ?? output ?? detectedOutput ?? 'hwp' : null
  const savedKind: FormKind | null = kind === 'slides' ? 'pptx' : kind === 'sheet' ? 'xlsx'
    : reportFile === 'docx' ? 'docx' : reportFile === 'hwp' ? 'hwpx' : null
  // The agent's saved form comes before the project's (`form_files.for_session`); its row is read by id.
  const agentFormId = savedKind ? sessionAgent?.formFiles?.[savedKind] ?? '' : ''
  const [agentFormRow, setAgentFormRow] = useState<FileRow | null>(null)
  useEffect(() => {
    setAgentFormRow(null)
    if (!agentFormId) return
    let live = true
    void filesApi.get(agentFormId).then((row) => { if (live) setAgentFormRow(row) }).catch(() => {})
    return () => { live = false }
  }, [agentFormId])
  const savedOpen = !!savedKind && !attachedForm && !session?.formFiles?.[savedKind]
  const savedFromAgent = savedOpen && !!agentFormId && agentFormRow?.id === agentFormId
  const savedForm = savedFromAgent
    ? agentFormRow ?? undefined
    : savedOpen && !agentFormId
      ? project?.formRows?.find((row) => row.id === project?.formFiles?.[savedKind!])
      : undefined
  const savedSource: 'agent' | 'project' = savedFromAgent ? 'agent' : 'project'
  const savedFormOff = savedKind
    ? savedFormsOff ? savedFormsOff.includes(savedKind) : session?.formFiles?.[savedKind] === ''
    : false
  // Past the empty screen, which has its own gallery button.
  const started = (session?.messages.length ?? 0) > 0
  // A conversation with an agent opens on the agent's web search default; the person still changes it per turn.
  const agentSearch = sessionAgent?.webSearchDefault
  useEffect(() => {
    if (agentSearch && !started) setWebSearchMode(agentSearch)
  }, [sessionId, sessionAgent?.id, agentSearch, started])
  const model = sessionView(models.find(
    (candidate) => candidate.id === effectiveModelId(session, turnKind, agents, modelByKind),
  ), session)
  // A strict-local model gets no network tool: it asks before any query leaves (or sends queries
  // alone), unless the admin turned that off; the control follows the turn, not the preference.
  const strictLocalWebSearch = useStore((s) => s.strictLocalWebSearch)
  const searchBlocked = Boolean(model?.strictLocal) && strictLocalWebSearch === 'off'
  const searchAsks = Boolean(model?.strictLocal) && !searchBlocked
  const sendsWebSearch = webSearch && !searchBlocked
  // a skill's own `web_search` never runs inside the boundary
  const effectiveWebSearch = sendsWebSearch && !searchAsks
  const sentWebSearch: WebSearchSetting = !sendsWebSearch
    ? false
    : webSearchMode === 'auto'
      ? 'auto'
      : true
  // 자동 is the default and needs no chip; 항상 and 끔 do, and so does a model that blocks search.
  // The default says nothing: an internal model's search asks when it comes to it. Search words
  // that leave without asking are always said.
  const webSearchChip = canWebSearch && (webSearchMode !== 'auto'
    ? webSearch || !(searchBlocked || searchAsks)
    : webSearch && searchAsks && strictLocalWebSearch === 'allow')
  const agentSkillAllowlist = sessionAgent?.skillIds
  const agentToolAllowlist = sessionAgent?.tools
  const recommended = new Set(project?.skillIds ?? [])
  const usableSkills = skills
    .filter(
      (skill) =>
        skill.enabled &&
        // A hidden part (`listed: false`) is not offered; one already on the turn stays.
        (isListed(skill) || activatedSkillIds.includes(skill.id)) &&
        (skill.kinds.length === 0 || skill.kinds.includes(kind)) &&
        (agentSkillAllowlist === undefined ||
          agentSkillAllowlist === null ||
          agentSkillAllowlist.includes(skill.id)),
    )
    .sort((left, right) => Number(recommended.has(right.id)) - Number(recommended.has(left.id)))

  const skillUnavailableReason = (skill: Skill): string | null => {
    if (skill.requiredTools.length === 0) return null
    if (kind !== 'chat') {
      // Its calculation or check runs on the server around the writing (`runsOnServer`).
      return runsOnServer(skill) ? null : t('이 화면에서는 도구가 필요한 스킬을 사용할 수 없습니다.')
    }
    if (!model?.supportsTools) {
      return t('선택한 모델이 도구 호출을 지원하지 않습니다.')
    }
    if (agentToolAllowlist !== undefined && agentToolAllowlist !== null) {
      const denied = skill.requiredTools.filter((name) => !agentToolAllowlist.includes(name))
      if (denied.length > 0) {
        return t('에이전트에서 허용하지 않는 필수 도구가 있습니다: {tools}').replace(
          '{tools}',
          denied.join(', '),
        )
      }
    }
    if (skill.requiredTools.includes('web_search') && !effectiveWebSearch) {
      return searchBlocked || searchAsks
        ? t('내부 전용 모델에서는 웹 검색을 사용할 수 없습니다.')
        : t('먼저 웹 검색을 켜세요.')
    }
    const unavailable = skill.requiredTools.filter((name) => {
      if (name === 'search_knowledge') return !(sessionAgent?.hasKnowledge || sessionAgent?.lentKnowledge)
      return !availableTools.some((tool) => tool.name === name && tool.available)
    })
    return unavailable.length > 0
      ? t('필수 도구를 사용할 수 없습니다: {tools}').replace(
          '{tools}',
          unavailable.join(', '),
        )
      : null
  }
  // A tool skill a document turn may still pick: the server runs its part.
  const serverNote = (skill: Skill): string | null =>
    kind !== 'chat' && skill.requiredTools.length > 0 && runsOnServer(skill)
      ? t('작성 전후에 자동으로 계산·검사합니다')
      : null
  const activeSkills = activatedSkillIds
    .map((id) => usableSkills.find((skill) => skill.id === id))
    .filter(
      (skill): skill is Skill =>
        skill !== undefined && skillUnavailableReason(skill) === null,
    )
    .slice(0, 3)
  // Empty `kinds` = every surface; an own copy and its catalogue original shown once.
  const pickableAgents = distinctAgents(
    agents.filter((a) => a.enabled && !a.originGone), user?.id)
  const usableAgents = pickableAgents.filter(
    (a) => a.enabled && (a.kinds.length === 0 || a.kinds.includes(kind)),
  )
  // 「+」 › 에이전트: this screen's agents first, then the rest on their own screens; media screens keep to their own.
  const screenOrder = isMedia
    ? usableAgents
    : [...usableAgents, ...pickableAgents.filter((a) => a.enabled && !usableAgents.includes(a))]
  // Own agents, then 「공유된 에이전트」 (others' shared ones, under their names).
  const menuAgents = [...screenOrder.filter((a) => a.ownerId === user?.id), ...screenOrder.filter((a) => a.ownerId !== user?.id)]
  const firstShared = menuAgents.findIndex((a) => a.ownerId !== user?.id)
  const usableConnectors = connectors.filter(
    (c) => c.installed && (c.kinds.length === 0 || c.kinds.includes(kind)),
  )
  const activeConnectors = usableConnectors.filter((c) => c.enabled && c.status === 'connected')
  // Per picture or per call — never `creditCost` (per 1k tokens).
  const estimate = isMedia
    ? turnKind === 'image'
      ? (model?.creditPerImage ?? 0)
      : (model?.creditPerCall ?? model?.creditCost ?? 0)
    : 0
  // A narration model priced by tokens has no figure to show before it has run.
  const tokenPricedAudio = turnKind === 'av' && !model?.creditPerCall && (model?.creditCost ?? 0) > 0
  const codeFigure = turnKind === 'image' && !!FIGURE_STYLES[imageOptions.style] && !modelDrawsFigure(model)
  const priceSentence = codeFigure
    // Shapes drawn by code from a text model's flowchart, not priced as a picture.
    ? t('도식은 텍스트 모델이 생성합니다 · 이미지 요금 없음')
    : turnKind === 'image' && FIGURE_STYLES[imageOptions.style]
      ? t.n('선택한 이미지 모델이 생성합니다 · 예상 {n} 크레딧', estimate)
      : turnKind === 'av' && model && estimate === 0 && !tokenPricedAudio
        ? t('무료')
        : tokenPricedAudio
          ? t('사용한 만큼 크레딧 차감')
          : t.n('예상 {n} 크레딧', estimate)
  // The choices that differ from the default, and the one figure each maker always has.
  const optionSummary = turnKind === 'image'
    ? [servedAspect(imageOptions.aspect, model), imageOptions.style !== '자동' && t(styleLabel(imageOptions.style))]
    : [avOptions.audioKind === 'music' && t(AUDIO_KIND_LABEL.music), t.n('{n}초', avOptions.durationSec)]
  // This session's own turn only.
  const streaming = !!sessionId && !!running[sessionId]
  // Gateway notice stands until the turn shows: running, or an answer growing.
  const lastAnswerLength = useStore((s) => {
    const last = s.sessions.find((c) => c.id === sessionId)?.messages.at(-1)
    return last?.role === 'assistant' ? last.content.length + (last.steps?.length ?? 0) : 0
  })
  useEffect(() => {
    if (chatError === t(GATEWAY_NOTICE) && (streaming || lastAnswerLength > 0)) setChatError(null)
  }, [chatError, streaming, lastAnswerLength, t])
  const busy = streaming
  // A picture or clip on its way cannot be stopped.
  const makingNow = streaming && (isMedia || !!session?.messages.at(-1)?.media)
  // Before the model list has answered, a send would go out on a guessed model; it waits.
  const modelsSettled = useStore((s) => s.modelsSettled)
  const modelCount = useStore((s) => s.models.length)
  const awaitingModels = !modelsSettled && modelCount === 0
  const readingAttachment = attachments.find(isReading)
  /** Enter pressed while a file uploads or the models load: sent as soon as that ends. */
  const [queuedSend, setQueuedSend] = useState(false)
  // An official skill being added: a send waits for it, so the skill is on that turn.
  const [adding, setAdding] = useState<string | null>(null)
  /** A new conversation's first turn: the text stays in the box until the server takes it. */
  const [startPending, setStartPending] = useState(false)
  const holdingStart = useRef(false)
  const heldSpoken = useRef(false)
  /** A send is on its way and its turn has not shown yet: a second Enter waits for it. */
  const submitting = useRef(false)
  const [secondSend, setSecondSend] = useState(false)
  useEffect(() => {
    if (busy) submitting.current = false
  }, [busy])
  /** The server took the first turn: the box empties before its state is carried over. */
  const releaseStart = () => {
    if (!holdingStart.current) return
    holdingStart.current = false
    liveAttachments.current = []
    setAttachments([])
    // spoken: only what was said went out, the typed text goes along to the conversation
    emptyStart(kind)
    if (heldSpoken.current) return
    liveValue.current = ''
    livePasted.current = []
    setValue('')
    setPasted([])
  }

  useEffect(() => {
    if (!editing) {
      if (messageEdit && messageEdit.sessionId !== sessionId) clearMessageEdit()
      if (editContext.current?.sessionId !== sessionId) editContext.current = null
      return
    }
    if (editContext.current?.sessionId === sessionId && editContext.current.messageId === editing.messageId) return
    if (busy || uploading || pendingPrivacy || privacyRetrying || recording || transcribing || modelSelectionPending || editSending.current) {
      clearMessageEdit()
      return
    }
    const target = session?.messages.find((message) => message.id === editing.messageId && message.role === 'user')
    if (!target || !sessionId) {
      clearMessageEdit()
      return
    }
    if (!editBackups.has(sessionId)) editBackups.set(sessionId, heldComposer(sessionId))
    editContext.current = { sessionId, messageId: target.id,
      sourceAttachmentIds: (target.attachments ?? []).flatMap((file) => file.id ? [file.id] : []) }
    activeRestoreToken.current = null
    setReusableSessionId(null)
    setChatError(null)
    liveValue.current = target.content
    setValue(target.content)
    // chips of the ordinary draft: `editBackups` holds them for the way back
    livePasted.current = []
    setPasted([])
    const files: FileRow[] = (target.attachments ?? []).filter((file) => !!file.id).map((file) => ({
      id: file.id!, name: file.name, size: typeof file.size === 'number' ? file.size : 0,
      mime: file.type || 'application/octet-stream', tokens: 0, projectId: projectId ?? null,
      sessionId, preview: '', error: null, createdAt: target.createdAt,
    }))
    liveAttachments.current = files
    setAttachments(files)
    requestAnimationFrame(() => { ref.current?.focus(); ref.current?.scrollIntoView({ block: 'nearest' }) })
    // One-time injection, not a draft update.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [messageEdit, sessionId])

  const cancelEditing = () => {
    if (editSending.current || !editContext.current) return
    const original = editBackups.get(editContext.current.sessionId)
    editBackups.delete(editContext.current.sessionId)
    editContext.current = null
    clearMessageEdit()
    setPendingPrivacy(null)
    setReusableSessionId(null)
    setChatError(null)
    activeRestoreToken.current = null
    if (original) restoreComposer(original)
    ref.current?.focus()
  }

  const deliverChat = async (
    targetSessionId: string | null,
    text: string,
    files: FileRow[],
    search: WebSearchSetting,
    skillIds: string[],
    action?: PrivacyAction,
    decisionToken?: string,
    restoreToken?: number,
    privacyModelId?: string,
  ) => {
    setChatError(null)
    const resolvedSessionId = targetSessionId ?? reusableSessionId
    const editScope = editContext.current?.forkId === resolvedSessionId ? editContext.current : null
    const origin = useStore.getState().activeSessionId
    const originPath = window.location.pathname
    const owner = useStore.getState().user?.id
    const epoch = useStore.getState().accountEpoch
    let acceptedHere = false
    const ownsView = () => {
      const state = useStore.getState()
      if (state.user?.id !== owner || state.accountEpoch !== epoch) return false
      if (!editScope) return true
      // Router effects may lag behind an already committed browser navigation.
      if (window.location.pathname !== originPath &&
        !(acceptedHere && window.location.pathname === `/s/${resolvedSessionId}`)) return false
      return (state.activeSessionId === origin && editContext.current === editScope) ||
        (acceptedHere && !editContext.current &&
          (state.activeSessionId === resolvedSessionId || state.activeSessionId === origin))
    }
    let attemptedSessionId = resolvedSessionId
    try {
      const acceptedSessionId = await send(resolvedSessionId, 'chat', text, {
        projectId,
        webSearch: search,
        attachments: files.map((file) => file.id),
        attachmentNames: files.map((file) => file.name),
        attachmentRoles: rolesFor(files),
        activatedSkillIds: skillIds,
        privacyAction: action,
        privacyDecisionToken: decisionToken,
        privacyModelId,
        reconcileBeforeRetry: Boolean(editScope),
        onSession: (id) => {
          if (!ownsView()) return
          acceptedHere = true
          attemptedSessionId = id
          // taken: the answer streams behind no dialog
          setPendingPrivacy(null)
          releaseStart()
          if (id !== sessionId) carriedComposer = heldComposer(id)
          const branched = editContext.current?.forkId === id
          if (branched) {
            editContext.current = null
            clearMessageEdit()
          }
          // Edit branch pushed (Back returns); a new conversation replaces /new/:kind.
          navigate(`/s/${id}`, branched ? undefined : { replace: true })
        },
      })
      if (!ownsView()) return
      if (!sessionId) navigate(`/s/${acceptedSessionId}`, { replace: true })
      activeRestoreToken.current = null
      setReusableSessionId(null)
      setPendingPrivacy(null)
    } catch (error) {
      if (!ownsView()) return
      if (error instanceof ChatSendRecoveryError) {
        setNotice(error.recovery === 'stored'
          ? t('새 대화에서 이미 전송된 메시지입니다. 저장된 답변을 확인한 뒤 다시 시도하세요.')
          : t('전송 여부를 확인하지 못했습니다. 새 대화를 새로고침해 확인한 뒤 다시 시도하세요.'))
        return
      }
      if (error instanceof PrivacyDecisionError) {
        // The decision dialog holds the turn now; the box is free again.
        releaseStart()
        const decisionSessionId = error.sessionId ?? resolvedSessionId
        setReusableSessionId(decisionSessionId)
        setPendingPrivacy({
          decision: error.decision,
          sessionId: decisionSessionId,
          text,
          attachments: files,
          activatedSkillIds: skillIds,
          webSearch: search,
          restoreToken: restoreToken ?? ++restoreSequence.current,
        })
        return
      }
      setReusableSessionId((current) => current ?? attemptedSessionId)
      if (editScope) throw error
      // Gateway timeout is not a refusal (the turn may be running): draft kept, no resend.
      if (error instanceof ApiError && [502, 503, 504].includes(error.status) && !refusedBeforeWrite(error) && attemptedSessionId) {
        setComposerRestore({
          sessionId: attemptedSessionId,
          value: '',
          attachments: [],
          activatedSkillIds: skillIds,
          error: t(GATEWAY_NOTICE),
        })
        void useStore.getState().openSession(attemptedSessionId)
        return
      }
      // A failure the server did not refuse leaves the question in the thread with its own failure box
      // and 「다시 시도」: restoring the text and a second error here would show both twice.
      if (!refusedBeforeWrite(error) && attemptedSessionId && threadHoldsFailedTurn(attemptedSessionId)) throw error
      // Branch on the code: `errorMessage` swallows machine strings.
      const notice = refusedSentence(error)
      // Via the store: the sending composer is unmounted by the time a refusal lands.
      setComposerRestore({
        sessionId: attemptedSessionId,
        value: text,
        attachments: files,
        activatedSkillIds: skillIds,
        error: notice,
      })
      throw error
    }
  }

  /** Why a send was refused, by its code. */
  function refusedSentence(error: unknown): string {
    return withRetryWait(refusalSentence(errorCode(error), t) ??
        errorMessage(error, t('요청을 보내지 못했습니다. 잠시 뒤 다시 시도하세요.')), error, t)
  }

  const dismissPrivacyDecision = () => {
    if (!pendingPrivacy || privacyRetrying) return
    // Only the submission owning the cleared composer restores it; a newer edit or upload revokes that.
    if (activeRestoreToken.current === pendingPrivacy.restoreToken) {
      activeRestoreToken.current = null
      liveValue.current = pendingPrivacy.text
      liveAttachments.current = pendingPrivacy.attachments
      liveActivatedSkillIds.current = pendingPrivacy.activatedSkillIds
      setValue(pendingPrivacy.text)
      setAttachments(pendingPrivacy.attachments)
      setActivatedSkillIds(pendingPrivacy.activatedSkillIds)
    }
    setReusableSessionId(pendingPrivacy.sessionId)
    setPendingPrivacy(null)
  }

  // Grows to the cap, then scrolls; remeasured on width change or web-font load.
  useEffect(() => {
    const el = ref.current
    if (!el) return
    let width = el.clientWidth
    const fit = () => {
      el.style.height = 'auto'
      const full = el.scrollHeight
      // Short screen (phone, 200% zoom): at most a quarter of it, so the answer stays readable.
      const most = Math.max(72, Math.min(COMPOSER_MAX_PX, Math.round((window.visualViewport?.height ?? window.innerHeight) * 0.25)))
      el.style.height = `${Math.min(full, most)}px`
      el.style.overflowY = full > most ? 'auto' : 'hidden'
    }
    fit()
    const resized = new ResizeObserver(() => {
      if (el.clientWidth === width) return
      width = el.clientWidth
      fit()
    })
    resized.observe(el)
    let live = true
    void document.fonts?.ready.then(() => { if (live) fit() })
    return () => {
      live = false
      resized.disconnect()
    }
  }, [value])

  /** Shared picker, drop, and paste upload path. */
  const addFiles = async (offered: File[]) => {
    if (!offered.length || isMedia || editPending) return
    const editScope = editContext.current
    // Refused before uploading: an empty file or a program has nothing to read.
    const refused = offered.flatMap((file) => {
      const reason = attachRefusal(file, t)
      return reason ? [`${file.name} — ${reason}`] : []
    })
    const allowed = offered.filter((file) => !attachRefusal(file, t))
    setUploadFailed(refused)
    if (!allowed.length) return
    setUploading(true)
    // a long video says what reading it takes before it goes up; one that cannot be read stays
    const notes: string[] = []
    const picked: File[] = []
    for (const file of allowed) {
      const { note, refusal } = await mediaPreflight(file, t).catch(() => ({ note: null, refusal: null }))
      if (refusal) setUploadFailed((current) => [...current, `${file.name} — ${refusal}`])
      else picked.push(file)
      if (note) notes.push(note)
    }
    setMediaNotes(notes)
    if (!picked.length) {
      setUploading(false)
      return
    }
    // A file picked while an agent's conversation is being opened belongs to that conversation.
    const starting = agentStart.current
    let carriedTo: string | null = null
    try {
      const uploadSession = starting ? (await starting.catch(() => null)) ?? sessionId : sessionId
      if (starting && uploadSession && uploadSession !== sessionId) {
        carriedTo = uploadSession
        countLateUpload(uploadSession, 1)
      }
      const movedOn = () =>
        !!uploadSession && (!composerMounted.current || liveSessionId.current !== uploadSession)
      for (const file of picked) {
        setUploadProgress(null)
        const row = await uploadFile(file, {
          projectId: editing ? undefined : projectId ?? undefined,
          sessionId: editing ? undefined : uploadSession ?? undefined,
          onProgress: (sent, total) => {
            if (composerMounted.current) setUploadProgress({ name: file.name, sent, total })
          },
        }).catch((err) => {
          // Said where the chips are: a file that never arrived must not look attached.
              const label = `${file.name} — ${uploadFailure(err, t)}`
          if (movedOn()) failLate(uploadSession!, label)
          else setUploadFailed((current) => [...current, label])
          return null
        })
        if (!row || editContext.current !== editScope) continue
        if (editScope && useStore.getState().activeSessionId !== uploadSession) continue
        if (movedOn()) {
          // Composer moved on: the file follows the conversation it was uploaded for.
          attachLate(uploadSession!, row)
          continue
        }
        if (!composerMounted.current) continue
        setAttachments((current) => {
          activeRestoreToken.current = null
          const next = [...current, row]
          liveAttachments.current = next
          return next
        })
      }
    } finally {
      if (carriedTo) countLateUpload(carriedTo, -1)
      if (composerMounted.current) {
        setUploading(false)
        setUploadProgress(null)
      }
    }
  }

  // Media surfaces take no attachments.
  const { over: dragging, handlers: dropHandlers } = useFileDrop(
    (files) => void addFiles(files),
    !isMedia && !editPending,
  )
  const onPasteFiles = usePasteFiles((files) => void addFiles(files))
  // Long paste folds into a chip: sent with the message, opened into the box, or attached as a file.
  const onPaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    onPasteFiles(e)
    if (e.defaultPrevented || editing) return
    const text = e.clipboardData?.getData('text/plain') ?? ''
    if (text.length <= PASTE_FOLD) return
    e.preventDefault()
    activeRestoreToken.current = null
    setPasted((current) => {
      const next = [...current, text]
      livePasted.current = next
      return next
    })
  }
  const dropPasted = (index: number) =>
    setPasted((current) => {
      const next = current.filter((_, at) => at !== index)
      livePasted.current = next
      return next
    })
  const openPasted = (index: number) => {
    const text = livePasted.current[index] ?? ''
    dropPasted(index)
    const next = liveValue.current.trim() ? `${liveValue.current.replace(/\s+$/, '')}\n\n${text}` : text
    liveValue.current = next
    if (!editing) draftStore.set(draftKey, next)
    setValue(next)
    requestAnimationFrame(() => ref.current?.focus())
  }
  const attachPasted = (index: number) => {
    const text = livePasted.current[index] ?? ''
    dropPasted(index)
    void addFiles([new File([text], t('붙여넣은-텍스트.txt'), { type: 'text/plain' })])
  }
  const typedLength = value.length + pasted.reduce((sum, text) => sum + text.length + 2, 0)

  /** The office editor beside the chat is being asked about unsaved edits: one send at a time. */
  const checkingEdits = useRef(false)
  const submitRef = useRef<(spoken?: string) => void>(() => undefined)
  const submit = (spoken?: string, editsChecked = false) => {
    const text = (spoken ?? [value.trim(), ...livePasted.current].filter(Boolean).join('\n\n')).trim()
    if (text.length > MESSAGE_LIMIT) {
      setChatError(t('메시지는 200,000자까지 보낼 수 있습니다. 긴 자료는 「파일·사진 첨부」로 올리세요.'))
      return
    }
    if (text && !spoken && !editing && !busy && (uploading || awaitingModels || adding !== null)) {
      setQueuedSend(true)
      return
    }
    setQueuedSend(false)
    if (text && !editing && (submitting.current || holdingStart.current)) {
      // 「Enter」 twice before the first turn showed: one question, said so.
      setSecondSend(true)
      window.setTimeout(() => setSecondSend(false), 3000)
      return
    }
    if (startPending || !text || busy || composing.current || modelSelectionPending || uploading || editSending.current || pendingPrivacy) return
    if (!editing && !making && (kind === 'chat' || kind === 'report' || kind === 'slides' || kind === 'sheet') && !editsChecked && hasOfficeEditor(sessionId)) {
      // the agent edits the saved file (an office document's, a sheet's, or the web slides'): unsaved hand
      // edits (asked of the editor now, not as last polled) are saved or dropped first
      if (checkingEdits.current) return
      checkingEdits.current = true
      void askAboutEdits(sessionId!)
        .then((go) => {
          checkingEdits.current = false
          if (go) submit(spoken, true)
        })
        .catch(() => {
          checkingEdits.current = false
        })
      return
    }
    if (editing && editContext.current) {
      if (sessionId && useStore.getState().running[sessionId]) return
      const context = editContext.current
      const origin = sessionId
      const originPath = window.location.pathname
      const owner = useStore.getState().user?.id
      const epoch = useStore.getState().accountEpoch
      const ownsAccount = () => useStore.getState().user?.id === owner && useStore.getState().accountEpoch === epoch
      const ownsEdit = () => ownsAccount() && editContext.current === context &&
        useStore.getState().activeSessionId === origin && window.location.pathname === originPath
      const search = sentWebSearch
      const skillIds = activeSkills.map((skill) => skill.id)
      const selectedFiles = attachments
      editSending.current = true
      setEditPending(true)
      setMessageEditBusy(true)
      setChatError(null)
      void (async () => {
        try {
          if (!context.forkId) {
            const fork = await forkBeforeMessage(context.sessionId, context.messageId)
            context.forkId = fork.sessionId
            context.files = fork.attachments
            context.attachmentIdMap = fork.attachmentIdMap
          }
          // Navigating away while the fork request was pending must not send from another view.
          if (!ownsEdit()) return
          const files = selectedFiles.map((file) => {
            if (!context.sourceAttachmentIds.includes(file.id)) return file
            const clonedId = context.attachmentIdMap?.[file.id]
            const cloned = context.files?.find((candidate) => candidate.id === clonedId)
            if (!cloned) throw new Error(t('첨부 파일을 복사하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
            return cloned
          })
          context.files = [...(context.files ?? []), ...files.filter((file) => !context.files?.some((existing) => existing.id === file.id))]
          const restoreToken = ++restoreSequence.current
          activeRestoreToken.current = restoreToken
          liveValue.current = ''
          liveAttachments.current = []
          liveActivatedSkillIds.current = []
          setValue('')
          setAttachments([])
          setActivatedSkillIds([])
          await deliverChat(context.forkId, text, files, search, skillIds, undefined, undefined, restoreToken)
        } catch (error) {
          if (!ownsEdit()) return
          liveValue.current = text
          liveAttachments.current = selectedFiles.map((file) => {
            const clonedId = context.attachmentIdMap?.[file.id]
            return context.files?.find((candidate) => candidate.id === clonedId) ?? file
          })
          liveActivatedSkillIds.current = skillIds
          setValue(text)
          setAttachments(liveAttachments.current)
          setActivatedSkillIds(skillIds)
          setChatError(errorMessage(error, t('수정한 메시지를 보내지 못했습니다. 잠시 뒤 다시 시도하세요.')))
        } finally {
          if (ownsAccount()) {
            editSending.current = false
            setEditPending(false)
            setMessageEditBusy(false)
          }
        }
      })()
      return
    }
    clearMediaError()
    // A file the server could not read adds nothing to the turn; its chip goes with the send.
    const readableAttachments = attachments.filter((f) => !f.error)
    const attachmentIds = readableAttachments.map((f) => f.id)
    const attachmentLabels = readableAttachments.map((f) => f.name)
    const sentAttachments = readableAttachments
    const sentSkillIds = activeSkills.map((skill) => skill.id)
    setChatError(null)
    const restoreToken = ++restoreSequence.current
    activeRestoreToken.current = turnKind === 'chat' ? restoreToken : null
    // A new conversation keeps the text read-only until the server takes the turn; skills stay on.
    const startSettled = () => {
      holdingStart.current = false
      submitting.current = false
      setStartPending(false)
    }
    submitting.current = true
    // No sign of the turn: reload the conversation from the server.
    const resyncFrom = sessionId
    window.setTimeout(() => {
      if (!submitting.current) return
      submitting.current = false
      if (resyncFrom) void useStore.getState().openSession(resyncFrom)
    }, 15_000)
    if (sessionId) {
      // A maker does not read the attachments: they wait for the next question.
      if (!making) {
        liveAttachments.current = []
        setAttachments([])
      }
      if (!spoken) {
        // a spoken turn sends only what was said: the text typed before it stays
        liveValue.current = ''
        livePasted.current = []
        setValue('')
        setPasted([])
      }
    } else {
      holdingStart.current = true
      heldSpoken.current = !!spoken
      setStartPending(true)
    }
    if (editSource && sessionId) {
      // Not streamed, like a picture: `editImage` writes both halves from one call.
      void editImage(sessionId, text, editSource).finally(startSettled)
      return
    }
    // The conversation a maker starts from the home screen is a chat; what it does not use goes along.
    const waiting = attachments
    const releaseMade = (id: string) => {
      releaseStart()
      if (making) carriedComposer = { ...heldComposer(id), attachments: waiting }
    }
    if (making && sessionId) setMaking(null)
    if (turnKind === 'av') {
      void generateAudio(sessionId, text, {
        projectId,
        startIn: kind,
        onSession: (id) => {
          releaseMade(id)
          navigate(`/s/${id}`, { replace: true })
        },
      }).finally(startSettled)
      return
    }
    if (turnKind === 'image') {
      // Not streamed: `generateImages` writes both halves from one call.
      void generateImages(sessionId, text, {
        projectId,
        startIn: kind,
        onSession: (id) => {
          releaseMade(id)
          navigate(`/s/${id}`, { replace: true })
        },
      }).finally(startSettled)
      return
    }
    // Document requests in chat start a report/slides conversation; an open or requested office document is written in its editor;
    // a long report asked as an HWP/Word file goes to the report surface (`officeReportRequest`).
    const documentOpen = useStore.getState().artifacts.some((a) =>
      (a.kind === 'hwp' || a.kind === 'docx' || a.kind === 'pptx') && !!sessionId &&
      a.sessionId === sessionId)
    const reportAsFile = !!officeReportRequest(text) &&
      useStore.getState().enabledKinds.includes('report')
    const officeHere = documentOpen || (!reportAsFile &&
      (NAMES_HWP.test(text) || NAMES_DOCX.test(text) || NAMES_PPTX.test(text)))
    const movable =
      kind === 'chat' && !session?.pipelineId && !sessionAgent?.pipelineId && !officeHere
    // A form attached in chat makes the document it is a form for: a PowerPoint form a deck,
    // a Word or 한글 form a report.
    const chatForm = readableAttachments.find((file) =>
      followable(file) && file.form?.kind !== 'xlsx' && formRoleOf(file, liveFormRoles.current[file.id]) === 'form')
    const formSurface = chatForm ? (chatForm.form?.kind === 'pptx' ? 'slides' : 'report') : null
    const detected = movable ? formSurface ?? handoffSurface(text) : null
    const agentHandoff =
      movable && sessionId && sessionAgent
        ? agentHandoffSurface(text, sessionAgent.kinds, agentDocumentNames(sessionAgent))
        : null
    const generalHandoff = detected && !session?.agentId ? detected : null
    // Earlier turns go along as material (「대화 기록.txt」 plus files), so a deck can reuse values computed above.
    const carried = agentHandoff ?? (sessionId && (session?.messages.length ?? 0) > 0 ? generalHandoff : null)
    // The document surface writes with its own default model: said, not switched silently.
    const surfaceModel = (target: SessionKind) => {
      const next = models.find((m) => m.id === modelByKind[target])
      if (next && model && next.id !== model.id) {
        setNotice(t('문서는 문서 화면의 기본 모델을 사용해 작성합니다: {model}').replace('{model}', next.label))
      }
    }
    // The skills on go along to the document, those that work there; the rest are named.
    const skillsFor = (target: SessionKind) => {
      surfaceModel(target)
      const fits = activeSkills.filter((s) => (s.kinds.length === 0 || s.kinds.includes(target)) && s.requiredTools.length === 0)
      const left = activeSkills.filter((s) => !fits.includes(s))
      if (left.length) {
        setNotice(t('이 화면에서 사용할 수 없어 제외한 스킬: {skills}').replace('{skills}', left.map((s) => s.name).join(', ')))
      }
      return fits.map((s) => s.id)
    }
    if (carried && sessionId) {
      void handOff(sessionId, carried, text, {
        attachments: sentAttachments,
        attachmentRoles: rolesFor(sentAttachments),
        webSearch: sentWebSearch,
        activatedSkillIds: skillsFor(carried),
        onSession: (id) => navigate(`/s/${id}`),
      }).finally(startSettled).catch((error: unknown) => {
        setComposerRestore({
          sessionId,
          value: text,
          attachments: sentAttachments,
          activatedSkillIds: sentSkillIds,
          error: errorMessage(error, t('문서 작성으로 넘어가지 못했습니다. 다시 시도하세요.')),
        })
      })
      return
    }
    const handoff = generalHandoff
    if (handoff) {
      let landedHandoffSessionId = sessionId
      void send(null, handoff, text, {
        projectId,
        webSearch: sentWebSearch,
        attachments: attachmentIds,
        attachmentNames: attachmentLabels,
        attachmentRoles: rolesFor(readableAttachments),
        activatedSkillIds: skillsFor(handoff),
        onSession: (id) => {
          landedHandoffSessionId = id
          releaseStart()
          if (id !== sessionId) carriedComposer = heldComposer(id)
          navigate(`/s/${id}`, { replace: !sessionId })
        },
      }).finally(startSettled).catch((error: unknown) => {
        const freshnessRefusal = errorCode(error) === 'freshness_verification_unavailable'
        setComposerRestore({
          sessionId: freshnessRefusal ? landedHandoffSessionId : sessionId,
          value: text,
          attachments: sentAttachments,
          activatedSkillIds: sentSkillIds,
          error: refusedBeforeWrite(error) ? refusedSentence(error) : '',
        })
      })
      return
    }
    if (kind === 'chat') {
      void deliverChat(
        sessionId ?? reusableSessionId,
        text,
        sentAttachments,
        sentWebSearch,
        sentSkillIds,
        undefined,
        undefined,
        restoreToken,
      ).finally(startSettled).catch(() => undefined)
      return
    }
    // The 형식 pick is spent the same way, and handed back if the send is refused.
    const sentPick = fresh && (kind === 'report' || kind === 'slides') ? output : null
    if (sentPick) setOutputPick(kind as 'report' | 'slides', null)
    // Reassigned by `onSession` when this turn creates the session.
    let landedSessionId = sessionId
    void send(sessionId, kind, text, {
      projectId,
      webSearch: sentWebSearch,
      attachments: attachmentIds,
      attachmentNames: attachmentLabels,
      attachmentRoles: rolesFor(readableAttachments),
      ...(savedFormsOff ? { savedFormsOff } : {}),
      activatedSkillIds: sentSkillIds,
      // a file picked beside the surface chips; else the server reads the request (한글 when it
      // names none). A deck is always a PowerPoint file.
      outputFormat: !fresh ? undefined
        : kind === 'report' ? (formOutput as ReportOutput | null) ?? (output as ReportOutput | null) ?? undefined
          : kind === 'slides' ? 'pptx' : undefined,
      // Sending from /new/:kind creates a session; the URL has to follow it.
      onSession: (id) => {
        landedSessionId = id
        releaseStart()
        if (id !== sessionId) carriedComposer = heldComposer(id)
        navigate(`/s/${id}`, { replace: true })
      },
    })
      .finally(startSettled)
      .catch((error: unknown) => {
        // Refused before the server stored it: restore the draft via the store (see `deliverChat`).
        setComposerRestore({
          sessionId: landedSessionId,
          value: text,
          attachments: sentAttachments,
          activatedSkillIds: sentSkillIds,
          error: refusedBeforeWrite(error) ? refusedSentence(error) : '',
        })
        // Session row rolled back with the refusal: hand the pick back unless a newer one exists.
        const surface = kind as 'report' | 'slides'
        if (sentPick && !useStore.getState().outputPick[surface]) setOutputPick(surface, sentPick)
      })
  }

  // A queued Enter goes out once the upload or the model list is done.
  useEffect(() => {
    if (!queuedSend || uploading || awaitingModels || adding !== null) return
    submit()
    // `submit` reads the latest render; the gates decide when.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [queuedSend, uploading, awaitingModels, adding])
  // Another conversation or surface: nothing held from the last one applies.
  useEffect(() => {
    holdingStart.current = false
    setStartPending(false)
    setQueuedSend(false)
  }, [sessionId, kind])
  const makerScope = useRef(sessionId)
  useEffect(() => {
    if (makerScope.current === sessionId) return
    makerScope.current = sessionId
    setMaking(null)
  }, [sessionId])
  const pickMaker = (next: 'image' | 'av' | null) => {
    setMaking(next)
    requestAnimationFrame(() => ref.current?.focus())
  }
  const suggested = makers.length > 0 && !making && !editing && !editSource && !busy ? askedMedia(value) : null
  const suggestedMaker = suggested && makers.includes(suggested) ? suggested : null

  const toggleSkill = (id: string, selected: boolean, _picked?: Skill) => {
    activeRestoreToken.current = null
    const next = selected
      ? activeSkills.filter((skill) => skill.id !== id).map((skill) => skill.id)
      : [...activeSkills.map((skill) => skill.id), id]
    liveActivatedSkillIds.current = next
    setActivatedSkillIds(next)
    // Saved server-side in a conversation — except while editing, where cancel must undo it.
    if (sessionId && kind !== 'image' && kind !== 'av' && !editing) void setSessionSkills(sessionId, next)
  }
  // 공식 스킬 not added yet: picking one adds it to the person's skills and switches it on.
  const officialToAdd = skillStore.filter(
    (s) =>
      s.official &&
      !s.installed &&
      s.enabled &&
      isListed(s) &&
      !skills.some((mine) => mine.originId === s.id) &&
      (s.kinds.length === 0 || s.kinds.includes(kind)) &&
      (agentSkillAllowlist === undefined || agentSkillAllowlist === null),
  )
  const addOfficial = async (s: Skill) => {
    if (adding) return
    setAdding(s.id)
    try {
      await installSkill(s.id)
      const copy = useStore.getState().skills.find((mine) => mine.originId === s.id)
      if (copy) toggleSkill(copy.id, false, copy)
    } catch {
      setNotice(t('스킬을 추가하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
    } finally {
      setAdding(null)
    }
  }
  // Voice conversation: speak, hear the answer read by the self-hosted voice. Needs dictation and such a model.
  const voiceMode = useVoiceMode()
  // A voice conversation begun while dictating ends the dictation: the microphone is the conversation's.
  useEffect(() => {
    if (!voiceMode) return
    dropMic()
    setRecording(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [voiceMode])
  const defaultAudio = useStore((s) => s.modelByKind.av)
  const voiceModel =
    models.find((m) => m.id === defaultAudio && m.speechEndpoint && m.strictLocal && m.dataBoundary === 'self_hosted') ??
    models.find((m) => m.speechEndpoint && m.strictLocal && m.dataBoundary === 'self_hosted' && m.kinds.includes('av'))
  const canVoice = canRecord && !!voiceModel && turnKind === 'chat'
  // Everything but dictation, model and send sits behind 「+」; active options show as chips.
  const showSkills = !isMedia
  // A phone's row has room for one microphone: the voice conversation starts from 「+」.
  const voiceInMenu = phone && canVoice && !voiceMode
  // Less common tools, one level down.
  const hasMore = showSkills || (!making && (usableConnectors.length > 0 || menuAgents.length > 0 || !isMedia))
  const pickedMore = activeSkills.length + (sessionAgent ? 1 : 0)
  const hasTools =
    !isMedia || makers.length > 0 || showSkills || canWebSearch || usableConnectors.length > 0 ||
    menuAgents.length > 0 || voiceInMenu
  const closePlus = () => {
    setPlusOpen(false)
    setPlusView('main')
    setSkillQuery('')
  }
  const openPlusView = (view: PlusView) => {
    setPlusView(view)
    setSkillQuery('')
    if (view === 'skills' && !skillStoreLoaded) void loadSkillStore()
  }
  const shownSkills = skillQuery.trim()
    ? usableSkills.filter((s) => s.name.toLowerCase().includes(skillQuery.trim().toLowerCase()))
    : usableSkills
  const shownOfficial = skillQuery.trim()
    ? officialToAdd.filter((s) => s.name.toLowerCase().includes(skillQuery.trim().toLowerCase()))
    : officialToAdd
  const webSearchHelp: Record<WebSearchMode, string> = {
    auto: t('최신 정보나 날씨 등 필요한 질문에만 검색합니다.'),
    on: t('요청할 때마다 웹을 검색합니다.'),
    off: t('「검색해서」처럼 직접 요청할 때만 검색합니다.'),
  }
  const back = (title: string, to: PlusView = 'more') => (
    <>
      <ToolItem back icon={<ChevronLeft size={15} />} onClick={() => openPlusView(to)}>
        {t('뒤로')}
      </ToolItem>
      <MenuSeparator />
      <MenuLabel>{title}</MenuLabel>
    </>
  )
  const plusMenu = hasTools && (
    <Dropdown
      open={plusOpen}
      onOpenChange={(open) => {
        if (!open) return closePlus()
        setPlusOpen(true)
      }}
      sheet={phone}
      label={t('도구')}
      className={plusView === 'main' || plusView === 'more' ? 'min-w-64' : 'min-w-72'}
      trigger={({ open }) => (
        <button
          type="button"
          aria-label={t('도구')}
          title={t('파일·이미지·웹 검색·스킬·에이전트')}
          className={cn(
            'grid size-9 shrink-0 place-items-center rounded-full transition-colors hover:bg-elevated hover:text-fg',
            open ? 'bg-elevated text-fg' : 'text-muted',
          )}
        >
          <Plus size={18} />
        </button>
      )}
    >
      <div ref={plusViewRef} data-plus-view={plusView}>
        {plusView === 'main' && (
          <>
            {!isMedia && (
              <ToolItem
                icon={<Paperclip size={15} />}
                disabled={editPending}
                onClick={() => {
                  closePlus()
                  fileInput.current?.click()
                }}
              >
                {t('파일·사진 첨부')}
              </ToolItem>
            )}
            {!isMedia && (
              <ToolItem
                icon={<FolderOpen size={15} />}
                disabled={editPending}
                onClick={() => {
                  closePlus()
                  setFileBoxOpen(true)
                }}
              >
                {t('파일함에서 선택')}
              </ToolItem>
            )}
            {canWebSearch && (
              <ToolItem
                icon={<Globe size={15} />}
                label={`${t('웹 검색')}: ${webSearchModeLabel}`}
                submenu
                hint={webSearchModeLabel}
                onClick={() => openPlusView('web')}
              >
                {t('웹 검색')}
              </ToolItem>
            )}
            {!editing && makers.map((maker) => (
              <ToolItem
                key={maker}
                icon={maker === 'image' ? <ImagePlus size={15} /> : <Music size={15} />}
                hint={making === maker ? <Check size={14} /> : undefined}
                onClick={() => {
                  closePlus()
                  setVoiceMode(false)
                  if (editSource) setImageEdit(null)
                  pickMaker(making === maker ? null : maker)
                }}
              >
                {t(MAKER_LABEL[maker])}
              </ToolItem>
            ))}
            {voiceInMenu && (
              <ToolItem
                icon={<AudioLines size={15} />}
                label={t('음성 대화')}
                onClick={() => {
                  closePlus()
                  setVoiceMode(true)
                }}
              >
                {t('음성 대화')}
              </ToolItem>
            )}
            {hasMore && <MenuSeparator />}
            {hasMore && (
              <ToolItem
                icon={<Ellipsis size={15} />}
                label={t('더 보기')}
                submenu
                hint={pickedMore ? String(pickedMore) : undefined}
                onClick={() => openPlusView('more')}
              >
                {t('더 보기')}
              </ToolItem>
            )}
          </>
        )}
        {plusView === 'more' && (
          <>
            {back(t('더 보기'), 'main')}
            {!making && (menuAgents.length > 0 || !isMedia) && (
              <ToolItem
                icon={<AtSign size={15} />}
                label={t('에이전트')}
                submenu
                hint={sessionAgent?.name}
                onClick={() => openPlusView('agents')}
              >
                {t('에이전트')}
              </ToolItem>
            )}
            {showSkills && (
              <ToolItem
                icon={<Sparkles size={15} />}
                label={t('스킬')}
                submenu
                hint={activeSkills.length ? String(activeSkills.length) : undefined}
                onClick={() => openPlusView('skills')}
              >
                {t('스킬')}
              </ToolItem>
            )}
            {!making && usableConnectors.length > 0 && (
              <ToolItem
                icon={<Plug size={15} />}
                label={
                  activeConnectors.length
                    ? t.n('서비스 연결 {n}개', activeConnectors.length)
                    : t('서비스 연결')
                }
                submenu
                hint={activeConnectors.length ? String(activeConnectors.length) : undefined}
                onClick={() => openPlusView('connectors')}
              >
                {t('서비스 연결')}
              </ToolItem>
            )}
          </>
        )}
        {plusView === 'skills' && (
          <>
            {back(t('이번 요청에 적용할 스킬 (최대 3개)'))}
            <div className="px-1.5 pb-1">
              <input
                value={skillQuery}
                onChange={(e) => setSkillQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowDown') {
                    e.preventDefault()
                    plusViewRef.current?.querySelector<HTMLButtonElement>('[role="menuitemcheckbox"]:not(:disabled)')?.focus()
                  }
                }}
                placeholder={t('스킬 찾기')}
                aria-label={t('스킬 찾기')}
                className="h-8 w-full rounded-control border border-line bg-panel px-2.5 text-sm text-fg outline-none placeholder:text-faint focus:border-accent"
              />
            </div>
            {shownSkills.length === 0 && shownOfficial.length === 0 && (
              <p className="px-2.5 py-1.5 text-sm text-faint">
                {usableSkills.length === 0 ? t('아직 추가한 스킬이 없습니다.') : t('일치하는 스킬이 없습니다.')}
              </p>
            )}
            {shownSkills.map((s) => {
              const selected = activeSkills.some((skill) => skill.id === s.id)
              const unavailable = skillUnavailableReason(s)
              const limitReached = !selected && activeSkills.length >= 3
              return (
                <MenuItem
                  key={s.id}
                  checked={selected}
                  keepOpen
                  disabled={!!unavailable || limitReached}
                  title={limitReached ? t('최대 3개까지 선택할 수 있습니다.') : undefined}
                  hint={
                    unavailable ??
                    serverNote(s) ??
                    (recommended.has(s.id)
                      ? t('이 프로젝트의 스킬')
                      : t.n('약 {n} 토큰', s.estimatedTokens))
                  }
                  onClick={() => toggleSkill(s.id, selected)}
                >
                  {s.name}
                </MenuItem>
              )
            })}
            {shownOfficial.length > 0 && (
              <>
                <p className="px-2.5 pt-1.5 pb-0.5 text-xs text-faint">{t('공식 스킬 · 선택하면 내 스킬에 추가됩니다')}</p>
                {shownOfficial.map((s) => {
                  const unavailable = skillUnavailableReason(s)
                  const limitReached = activeSkills.length >= 3
                  return (
                    <MenuItem
                      key={s.id}
                      checked={false}
                      keepOpen
                      disabled={!!unavailable || limitReached || adding !== null}
                      title={limitReached ? t('최대 3개까지 선택할 수 있습니다.') : undefined}
                      hint={unavailable ?? (adding === s.id ? t('추가하는 중…') : serverNote(s) ?? t('공식'))}
                      onClick={() => void addOfficial(s)}
                    >
                      {s.name}
                    </MenuItem>
                  )
                })}
              </>
            )}
            <MenuSeparator />
            {usableSkills.length === 0 ? (
              <MenuItem icon={<Plus size={14} />} onClick={() => navigate('/customize?tab=skills&view=explore')}>
                {t('스킬 둘러보기')}
              </MenuItem>
            ) : (
              <MenuItem icon={<Plus size={14} />} onClick={() => navigate('/customize?tab=skills')}>
                {t('스킬 관리')}
              </MenuItem>
            )}
          </>
        )}
        {plusView === 'web' && (
          <>
            {back(t('웹 검색'), 'main')}
            {searchBlocked && (
              <p className="px-2.5 pb-1.5 text-xs text-warn">
                {t('이 모델은 외부에 연결하지 않으므로 웹 검색을 사용할 수 없습니다.')}
              </p>
            )}
            {searchAsks && strictLocalWebSearch !== 'allow' && (
              <p className="px-2.5 pb-1.5 text-xs text-muted">
                {t('검색이 필요하면 외부로 전송할 검색어를 보여 주고 확인을 요청합니다. 자료 내용은 전송하지 않습니다.')}
              </p>
            )}
            <div role="group" aria-label={t('웹 검색')}>
              {(['auto', 'on', 'off'] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  role="menuitemradio"
                  aria-checked={webSearchMode === mode}
                  disabled={searchBlocked}
                  onClick={() => {
                    setWebSearchMode(mode)
                    closePlus()
                  }}
                  className="flex w-full items-start gap-2.5 rounded-control px-2.5 py-1.5 text-left transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-55"
                >
                  <span className="mt-0.5 grid size-4 shrink-0 place-items-center text-accent" aria-hidden>
                    {webSearchMode === mode && <Check size={14} />}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-base text-fg">{webSearchModeLabels[mode]}</span>
                    <span className="block text-xs text-faint">{webSearchHelp[mode]}</span>
                  </span>
                </button>
              ))}
            </div>
          </>
        )}
        {plusView === 'connectors' && (
          <>
            {back(t('서비스 연결'))}
            {/* Account-wide, unlike the per-turn controls beside it. */}
            <p className="px-2.5 pb-1.5 text-xs text-faint">
              {t('계정 전체에 적용되는 설정입니다. 여기서 끄면 모든 대화에서 꺼집니다.')}
            </p>
            {usableConnectors.map((c) => (
              <MenuItem
                key={c.id}
                keepOpen
                icon={<span className="text-base">{c.icon}</span>}
                hint={c.status === 'connected' ? (c.enabled ? t('켜짐') : t('꺼짐')) : t('인증 필요')}
                onClick={() => c.status === 'connected' && toggleConnector(c.id)}
              >
                {c.name}
              </MenuItem>
            ))}
            <MenuSeparator />
            <MenuItem icon={<Plus size={14} />} onClick={() => navigate('/customize?tab=connectors')}>
              {t('서비스 연결 관리')}
            </MenuItem>
          </>
        )}
        {plusView === 'agents' && (
          <>
            {back(t('에이전트로 새 대화'))}
            {menuAgents.map((a, i) => {
              // An agent this screen does not offer opens on its own screen, which the row says.
              const startOn = usableAgents.includes(a) ? kind : agentStartKind(a, kind)
              const elsewhere = startOn !== kind
              const shared = i >= firstShared && firstShared >= 0
              return [
                i === firstShared && <MenuLabel key="shared-label">{t('공유된 에이전트')}</MenuLabel>,
                <MenuItem
                  key={a.id}
                  // Screen shown as a badge, never read as part of the agent's name.
                  label={elsewhere ? t('{name} — {kind} 화면에서 열림').replace('{name}', a.name).replace('{kind}', t(kindMeta[startOn].label)) : a.name}
                  hint={
                    elsewhere ? (
                      <span
                        aria-hidden
                        data-testid="agent-surface-badge"
                        className="rounded-full border border-line px-1.5 py-px text-xs text-faint"
                      >
                        {t(kindMeta[startOn].label)}
                      </span>
                    ) : shared ? (
                      a.official ? t('공식') : a.ownerName
                    ) : a.model ? (
                      a.model.split('/').pop()
                    ) : undefined
                  }
                  onClick={() => {
                    closePlus()
                    // Agent belongs to the session: picking one starts a conversation, carrying what was typed or attached.
                    const starting = newSession(startOn, { agentId: a.id, projectId })
                    agentStart.current = starting
                    void starting
                      .then((id) => {
                        carriedComposer = heldComposer(id)
                        navigate(`/s/${id}`)
                      })
                      .catch((err: unknown) => {
                        if (agentStart.current === starting) agentStart.current = null
                        // kept to save an office document's edits: nothing went wrong
                        if (err instanceof LeaveCancelled) return
                        setNotice(startFailure(err, t))
                      })
                  }}
                >
                  {a.name}
                </MenuItem>,
              ]
            })}
            {menuAgents.length > 0 && <MenuSeparator />}
            <MenuItem
              icon={<Plus size={14} />}
              onClick={() => {
                closePlus()
                navigate('/customize/agents/new')
              }}
            >
              {t('에이전트 만들기')}
            </MenuItem>
          </>
        )}
      </div>
    </Dropdown>
  )
  const micButton = canRecord && !phone && (
    <button
      onClick={() => void (recording ? stopRecording() : startRecording())}
      disabled={transcribing}
      className={cn(
        'grid size-9 shrink-0 place-items-center rounded-control transition-colors hover:bg-elevated hover:text-fg',
        recording ? 'text-danger' : 'text-muted',
      )}
      aria-label={recording ? t('녹음 끝내기') : t('음성 입력')}
      aria-pressed={recording}
      title={
        recording
          ? t('누르면 녹음을 끝내고 텍스트로 변환합니다.')
          : `${t('말한 내용을 텍스트로 입력합니다. 보내기 전에 수정할 수 있습니다.')} (${isMac() ? '⌘' : 'Ctrl'}+Shift+M)`
      }
    >
      {transcribing ? (
        <Loader2 size={16} className="animate-spin" />
      ) : (
        <Mic size={16} className={recording ? 'animate-pulse' : undefined} />
      )}
    </button>
  )
  /** A phone's microphone: held to talk, or tapped to start and stop. */
  const holdMicButton = phone && canRecord && !voiceMode && (
    <button
      type="button"
      disabled={transcribing}
      onPointerDown={(e) => {
        if (e.button !== 0) return
        e.currentTarget.setPointerCapture(e.pointerId)
        pressMic()
      }}
      onPointerUp={releaseMic}
      onPointerCancel={releaseMic}
      // A long press opens no menu or selection.
      onContextMenu={(e) => e.preventDefault()}
      // Keyboard and screen readers: a click toggles.
      onClick={(e) => {
        if (e.detail === 0) void (recorder.current ? stopRecording() : startRecording())
      }}
      className={cn(
        // The root font already makes it a full touch target on a phone.
        'grid size-9 shrink-0 touch-none select-none place-items-center rounded-full transition-colors [-webkit-touch-callout:none]',
        recording ? 'bg-danger text-white' : 'text-muted',
        holding && 'ring-4 ring-danger/25',
      )}
      aria-label={recording ? t('녹음 끝내기') : t('음성 입력')}
      aria-pressed={recording}
      data-testid="phone-mic"
      title={t('누르고 있는 동안 말하고 손을 떼면 텍스트로 입력됩니다. 짧게 누르면 다시 누를 때까지 듣습니다.')}
    >
      {transcribing ? (
        <Loader2 size={16} className="animate-spin" />
      ) : (
        <Mic size={16} className={recording && !holding ? 'animate-pulse' : undefined} />
      )}
    </button>
  )
  const voiceButton = canVoice && !phone && (
    <button
      onClick={() => setVoiceMode((on) => !on)}
      className={cn(
        'grid size-9 shrink-0 place-items-center rounded-control transition-colors hover:bg-elevated hover:text-fg',
        voiceMode ? 'text-accent' : 'text-muted',
      )}
      aria-label={voiceMode ? t('음성 대화 종료') : t('음성 대화')}
      aria-pressed={voiceMode}
      data-testid="voice-chat-button"
      title={t('음성으로 질문하고 답변을 들을 수 있습니다.')}
    >
      <AudioLines size={16} />
    </button>
  )
  const modelPicker = (variant: 'toolbar' | 'menu') => (
    <fieldset disabled={!!editing} className="contents">
    <ModelPicker
      key={editing ? 'editing' : turnKind}
      kind={turnKind}
      variant={variant}
      // The conversation's reasoning, else the home screen's pick for the next one.
      reasoning={offersReasoning(kind) && !isMedia && model?.reasoningControl === true ? {
        value: session ? session.reasoningMode ?? 'auto' : reasoningPick[kind] ?? 'auto',
        onChange: (mode) => {
          if (session) void setSessionReasoning(session.id, mode)
          else setReasoningPick(kind, mode)
        },
      } : undefined}
      sessionId={sessionId ?? reusableSessionId}
      homePick={startPick}
      onStartWithModel={async (model) => {
        setChatError(null)
        try {
          // a model picked before the conversation exists starts it, held in the browser;
          // the saved default is left alone
          const id = await newSession(kind, { projectId, model })
          carriedComposer = heldComposer(id)
          emptyStart(kind)
          setReusableSessionId(id)
          navigate(`/s/${id}`, { replace: true })
        } catch (error) {
          if (error instanceof LeaveCancelled) return
          setChatError(errorMessage(error, t('모델을 변경하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
        }
      }}
      onBusyChange={setModelSelectionPending}
    />
    </fieldset>
  )
  // One chip for a maker: its choices, model and price are behind it, so the box stays a prompt.
  const makerChip = isMedia && !editSource && (
    <span className="flex h-9 min-w-0 items-center rounded-control bg-accent-soft text-sm font-medium text-accent" data-testid="maker-chip">
      <Dropdown
        sheet={phone}
        label={t('만들기 옵션')}
        className="sm:w-[340px]"
        trigger={({ open }) => (
          <button
            type="button"
            aria-label={`${t('만들기 옵션')}: ${optionSummary.filter(Boolean).join(' · ')}`}
            title={priceSentence}
            aria-expanded={open}
            className={cn('flex h-9 items-center gap-1.5 rounded-control pl-2.5', making ? 'pr-1' : 'pr-2.5')}
          >
            {turnKind === 'image' ? <ImagePlus size={14} /> : <Music size={14} />}
            {model ? t(kindMeta[turnKind].label) : t('기본 모델 없음 · 모델 선택')}
            <ChevronDown size={13} aria-hidden />
          </button>
        )}
      >
        <p className="px-2.5 pt-2 pb-1 text-sm text-muted" data-testid="maker-price">{priceSentence}</p>
        {turnKind === 'image' ? <ImageOptions model={model} /> : <AvOptions />}
        <div className="mt-1 border-t border-line">{modelPicker('menu')}</div>
      </Dropdown>
      {making && (
        <button
          type="button"
          onClick={() => pickMaker(null)}
          aria-label={t(making === 'image' ? '이미지 만들기 취소' : '오디오 만들기 취소')}
          className={cn(chipRemove, 'mr-1 text-accent')}
        >
          <X size={12} />
        </button>
      )}
    </span>
  )
  const contextGauge = making ? null : (
    <ContextGauge
      sessionId={sessionId ?? reusableSessionId}
      kind={kind}
      projectId={projectId}
      draft={value}
      attachmentIds={attachments.filter((f) => !f.error).map((f) => f.id)}
      phone={phone}
    />
  )
  submitRef.current = (text) => submit(text)
  const sendButton = (
    <button
      onClick={streaming && sessionId ? () => stopStreaming(sessionId) : () => submit()}
      disabled={makingNow || (!value.trim() && !pasted.length && !streaming) || typedLength > MESSAGE_LIMIT || modelSelectionPending || editPending || startPending || queuedSend || !!pendingPrivacy}
      className={cn(
        'grid size-9 shrink-0 place-items-center rounded-full transition-colors',
        streaming
          ? 'bg-elevated text-fg'
          : 'bg-accent text-accent-fg hover:bg-accent-hover disabled:bg-elevated disabled:text-faint',
      )}
      aria-label={streaming ? t('중지') : editing ? t('수정 후 다시 보내기') : t('전송')}
      title={
        makingNow
          ? t('이미지와 오디오는 만드는 중에 멈출 수 없습니다')
          : streaming
          ? t('생성을 멈춥니다')
          : startPending
            ? t('보내는 중…')
          : modelSelectionPending
            ? t('모델 설정 저장 중…')
          : !value.trim() && !pasted.length
            ? t('메시지를 먼저 입력하세요')
          : typedLength > MESSAGE_LIMIT
            ? t('메시지는 200,000자까지 보낼 수 있습니다. 긴 자료는 「파일·사진 첨부」로 올리세요.')
              : uploading
                ? t('첨부 파일을 올리는 중입니다. 완료되면 보낼 수 있습니다.')
                : awaitingModels
                  ? t('모델을 불러오는 중입니다. 완료되면 보낼 수 있습니다.')
                  : readingAttachment
                    ? t('첨부 파일의 텍스트를 인식하는 중입니다({done}/{total}페이지). 지금 보내면 인식이 끝난 페이지만 사용합니다.')
                        .replace('{done}', String(readingAttachment.ocrDone ?? 0))
                        .replace('{total}', String(readingAttachment.ocrTotal ?? 0))
                    : isMedia ? priceSentence : t('Enter로도 보낼 수 있습니다')
      }
    >
      {streaming ? (
        <Square size={13} fill="currentColor" />
      ) : startPending || queuedSend ? (
        <Loader2 size={16} className="animate-spin" />
      ) : (
        <ArrowUp size={16} />
      )}
    </button>
  )

  return (
    <div className="relative mx-auto w-full max-w-3xl px-4 pb-[max(1rem,env(safe-area-inset-bottom))]" {...dropHandlers}>
      {dragging && (
        <div className="pointer-events-none absolute inset-x-4 inset-y-0 z-10 grid place-items-center rounded-panel border-2 border-dashed border-accent bg-accent-soft/90 text-base font-medium text-accent">
          <span className="flex items-center gap-2">
            <Paperclip size={15} />
            {t('여기에 놓으면 첨부됩니다')}
          </span>
        </div>
      )}
      <div className="rounded-panel border border-line bg-panel shadow-raised transition-colors has-[textarea:focus]:border-accent has-[textarea:focus]:ring-2 has-[textarea:focus]:ring-accent/30">
        {editing && (
          <div className="flex items-center gap-2 border-b border-line px-3 py-2 text-sm">
            <Pencil size={14} className="shrink-0 text-accent" />
            <span className="min-w-0 flex-1">{t('메시지 수정 · 보내면 새 대화로 이어집니다')}</span>
            <Button size="icon" variant="ghost" title={t('수정 취소')} aria-label={t('수정 취소')}
              disabled={editPending || privacyRetrying} onClick={cancelEditing}>
              <X size={14} />
            </Button>
          </div>
        )}
        {editSource && (
          <div className="flex items-center gap-2 border-b border-line px-3 py-2 text-sm" data-testid="image-edit-chip">
            <img src={fileUrl(editSource.src)} alt="" className="size-9 shrink-0 rounded-[4px] border border-line object-cover" />
            <span className="min-w-0 flex-1 truncate">
              <span className="font-medium">{t('수정할 이미지')}</span>
              <span className="text-faint"> · {editSource.name}</span>
            </span>
            <Button size="icon" variant="ghost" title={t('이미지 수정 취소')} aria-label={t('이미지 수정 취소')}
              onClick={() => setImageEdit(null)}>
              <X size={14} />
            </Button>
          </div>
        )}
        {(project ||
          attachments.length > 0 ||
          pasted.length > 0 ||
          uploadFailed.length > 0 ||
          uploading ||
          webSearchChip ||
          sessionAgent ||
          (!making && activeSkills.length > 0)) && (
          <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-3 py-2">
            {webSearchChip &&
              (searchBlocked ? (
                <Badge tone="warn">
                  <Globe size={11} />
                  {t('웹 검색 사용 안 함 · 외부에 연결하지 않는 모델입니다')}
                </Badge>
              ) : searchAsks ? (
                // strict-local: the model may ask; only queries would leave, after the card
                <Badge tone="accent" title={t('검색이 필요하면 외부로 전송할 검색어를 보여 주고 확인을 요청합니다. 자료 내용은 전송하지 않습니다.')}>
                  <Globe size={11} />
                  {strictLocalWebSearch === 'allow'
                    ? t('웹 검색: 검색어만 전송')
                    : t('웹 검색: 전송 전 확인')}
                </Badge>
              ) : (
                <Badge tone={webSearchMode === 'on' ? 'accent' : 'neutral'}>
                  <Globe size={11} />
                  {`${t('웹 검색')}: ${webSearchModeLabel}`}
                  <button
                    type="button"
                    onClick={() => setWebSearchMode('auto')}
                    aria-label={t('웹 검색을 자동으로 변경')}
                    title={t('웹 검색을 자동으로 변경')}
                    className={chipRemove}
                  >
                    <X size={12} />
                  </button>
                </Badge>
              ))}
            {sessionAgent && (
              <Badge tone="accent" title={t('이 대화의 에이전트')}>
                <AtSign size={11} />
                {sessionAgent.name}
              </Badge>
            )}
            {project && (
              <Badge tone="accent">
                <Boxes size={11} />
                {project.emoji} {project.name}
              </Badge>
            )}
            {!making && activeSkills.map((skill) => (
              <Badge key={skill.id} tone="accent">
                <Sparkles size={11} />
                {skill.name}
                <button
                  type="button"
                  onClick={() => toggleSkill(skill.id, true)}
                  aria-label={t('{name} 제거').replace('{name}', skill.name)}
                  className={chipRemove}
                >
                  <X size={12} />
                </button>
              </Badge>
            ))}
            {attachments.map((f, at) => {
              const reading = ocrNote(f, t)
              return (
              <span
                key={f.id}
                data-ocr={f.ocrState ?? undefined}
                data-media={f.mediaState ?? undefined}
                className={cn(
                  'flex items-center gap-1.5 rounded-control border px-1.5 py-0.5 text-xs',
                  f.error
                    ? 'border-warn/40 bg-warn/5 text-warn'
                    : 'border-line bg-elevated',
                )}
                title={
                  f.error ??
                  (reading
                    ? reading.text
                    : t.n('{n} 토큰', f.tokens))
                }
              >
                {isReading(f) || isWatching(f) ? (
                  <Loader2 size={10} className="animate-spin text-faint" />
                ) : (
                  <Paperclip size={10} className={f.error ? '' : 'text-faint'} />
                )}
                {f.name}
                {followable(f) && (
                  <FormRoleToggle
                    file={f}
                    role={formRoleOf(f, formRoles[f.id])}
                    onPick={(role) => setFormRoles((current) => ({ ...current, [f.id]: role }))}
                  />
                )}
                {f.form?.advice && (
                  <span className="text-warn" title={f.form.advice}>{t('양식으로 사용하려면 HWPX로 저장')}</span>
                )}
                {reading && (
                  <span className={reading.tone === 'warn' ? 'text-warn' : 'text-faint'}>
                    {reading.text}
                  </span>
                )}
                {f.error && <TriangleAlert size={10} />}
                <button
                  onClick={() => {
                    // Focus moves to the next chip's ×, else the box: never lost to the page.
                    const neighbour = attachments[at + 1] ?? attachments[at - 1]
                    setAttachments((current) => {
                      activeRestoreToken.current = null
                      const next = current.filter((item) => item.id !== f.id)
                      liveAttachments.current = next
                      return next
                    })
                    requestAnimationFrame(() => {
                      const label = neighbour ? t('{name} 제거').replace('{name}', neighbour.name) : ''
                      const chip = label
                        ? [...document.querySelectorAll<HTMLButtonElement>('[data-attachment-remove]')]
                          .find((button) => button.getAttribute('aria-label') === label)
                        : undefined
                      ;(chip ?? ref.current)?.focus()
                    })
                  }}
                  data-attachment-remove=""
                  className={chipRemove}
                  aria-label={t('{name} 제거').replace('{name}', f.name)}
                >
                  <X size={12} />
                </button>
              </span>
              )
            })}
            {pasted.map((text, at) => (
              <span
                key={`pasted-${at}`}
                className="flex items-center gap-1.5 rounded-control border border-line bg-elevated px-1.5 py-0.5 text-xs"
              >
                <FileText size={10} className="text-faint" />
                {t.n('붙여 넣은 텍스트 · {n}자', text.length)}
                <button type="button" onClick={() => openPasted(at)} className="text-accent hover:underline">
                  {t('펼치기')}
                </button>
                <button type="button" onClick={() => attachPasted(at)} className="text-accent hover:underline">
                  {t('파일로 첨부')}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    dropPasted(at)
                    requestAnimationFrame(() => ref.current?.focus())
                  }}
                  className={chipRemove}
                  aria-label={t('붙여 넣은 텍스트 제거')}
                >
                  <X size={12} />
                </button>
              </span>
            ))}
            {uploading && (
              <span
                data-testid="upload-progress"
                className="flex items-center gap-1.5 rounded-control border border-line bg-elevated px-1.5 py-0.5 text-xs text-faint"
              >
                <Loader2 size={10} className="animate-spin" />
                {uploadProgress && uploadProgress.total > 0
                  ? t('{name} 올리는 중 {percent}%')
                    .replace('{name}', uploadProgress.name)
                    .replace('{percent}', String(Math.floor((uploadProgress.sent / uploadProgress.total) * 100)))
                  : t('올리는 중')}
              </span>
            )}
            {uploading && mediaNotes.map((note) => (
              <p key={note} role="status" data-testid="media-estimate" className="w-full text-xs text-muted">{note}</p>
            ))}
            {attachments.some((f) => f.error) && (
              <p
                role="status"
                className="w-full truncate text-xs text-warn"
                title={attachments.filter((f) => f.error).map((f) => `${f.name} — ${f.error}`).join('\n')}
              >
                {attachments
                  .filter((f) => f.error)
                  .map((f) => `${f.name} — ${f.error}`)
                  .join(' · ')}
              </p>
            )}
            {uploadFailed.length > 0 && (
              <p role="alert" className="w-full text-xs text-danger">
                {t('첨부하지 못했습니다: {names}').replace('{names}', uploadFailed.join(' · '))}
              </p>
            )}
          </div>
        )}

        {voiceMode && canVoice && voiceModel && (
          <VoicePanel
            sessionId={sessionId}
            voices={voiceModel.voices ?? []}
            defaultVoice={voiceFor(voiceModel, 'sohee')}
            send={(text) => submitRef.current(text)}
          />
        )}

        {outputSurface && (
          <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-2.5 py-2">
            <OutputOptions
              surface={outputSurface}
              shown={formOutput ?? output ?? detectedOutput ?? (outputSurface === 'report' ? 'hwp' : 'pptx')}
              onPick={onPickOutput}
              onBlank={onBlankDocument}
              opening={openingDocument}
              stage={openingStage}
            />
            {savedForm && (
              <SavedFormChip
                name={savedForm.name}
                kind={savedKind ?? 'pptx'}
                source={savedSource}
                off={savedFormOff}
                onOff={(off) => setSavedFormsOff(off && savedKind ? [savedKind] : [])}
              />
            )}
          </div>
        )}

        {kind === 'sheet' && fresh && (
          <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-2.5 py-2">
            {savedForm && (
              <SavedFormChip
                name={savedForm.name}
                kind="xlsx"
                source={savedSource}
                off={savedFormOff}
                onOff={(off) => setSavedFormsOff(off ? ['xlsx'] : [])}
              />
            )}
            <button
              type="button"
              onClick={() => void blankSheet.start()}
              disabled={blankSheet.opening}
              aria-busy={blankSheet.opening}
              data-testid="blank-sheet"
              title={t('프롬프트 없이 편집기에서 빈 시트를 엽니다.')}
              className="flex h-8 items-center gap-1.5 rounded-control border border-line px-2.5 text-sm text-muted transition-colors hover:bg-elevated hover:text-fg disabled:opacity-60"
            >
              {blankSheet.opening ? <Loader2 size={13} className="animate-spin" /> : <Table2 size={13} />}
              {blankSheet.opening ? t('시트 편집기를 여는 중…') : t('빈 시트로 시작')}
            </button>
            {blankSheet.opening && blankSheet.stage && (
              <span role="status" className="flex h-8 items-center text-xs text-muted">
                {blankSheet.stage}
              </span>
            )}
          </div>
        )}

        {suggestedMaker && (
          // Offered, never done by itself: a wrong guess would cost credits.
          <div className="px-3 pt-2.5">
            <button
              type="button"
              data-testid="suggest-maker"
              onClick={() => pickMaker(suggestedMaker)}
              className="flex items-center gap-1.5 rounded-control border border-accent/40 bg-accent-soft px-2.5 py-1 text-sm text-accent transition-colors hover:border-accent"
            >
              {suggestedMaker === 'image' ? <ImagePlus size={13} /> : <Music size={13} />}
              {t(suggestedMaker === 'image' ? '이미지로 만들기' : '오디오로 만들기')}
            </button>
          </div>
        )}

        {making && attachments.length > 0 && (
          <p className="px-4 pt-2.5 text-xs text-muted phone:px-3" data-testid="maker-note">
            {t('첨부 파일은 사용하지 않으며 다음 질문까지 유지됩니다.')}
          </p>
        )}

          <textarea
            ref={ref}
            // On a phone focus opens the keyboard over what the person came to read.
            autoFocus={autoFocus && !phone}
            rows={1}
            value={value}
            readOnly={editPending || startPending}
            onCompositionStart={() => { composing.current = true }}
            onCompositionEnd={() => { composing.current = false }}
            onChange={(e) => {
              activeRestoreToken.current = null
              // 「@」 typed into an empty box picks an agent, as the menu's 에이전트 does.
              if (e.target.value === '@' && !liveValue.current && usableAgents.length > 0 && !editing) {
                setPlusView('agents')
                setPlusOpen(true)
                return
              }
              liveValue.current = e.target.value
              // Written synchronously: a send navigates before an effect would run.
              if (!editing) draftStore.set(draftKey, e.target.value)
              setValue(e.target.value)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Escape' && editing && !isImeKey(e)) {
                e.preventDefault()
                cancelEditing()
                return
              }
              if (holdToTalk(e)) return
              if (e.key === 'Enter' && !e.shiftKey && !isImeKey(e)) {
                e.preventDefault()
                submit()
              }
            }}
            onKeyUp={releaseToTalk}
            // File pastes only; text pastes are untouched.
            onPaste={onPaste}
            placeholder={
              recording && pushToTalk.current
                ? t('듣고 있습니다. 스페이스바에서 손을 떼면 텍스트로 입력됩니다.')
                : recording && holding
                  ? t('손을 떼면 텍스트로 입력됩니다.')
                : recording && phone
                  ? t('다시 누르면 끝납니다.')
                : transcribing
                  ? t('음성 인식 중…')
                  : phone && (editSource || pending?.stage === 'outline' || (session?.artifactId && (kind === 'report' || kind === 'slides')))
                    // One line on a phone: no example.
                    ? t('수정할 내용을 입력하세요')
                  : editSource
                    ? t('수정할 내용을 입력하세요. 예: 배경을 밤하늘로 바꿔 줘')
                  : pending
                    ? pending.stage === 'clarify'
                      ? t('답변을 입력하거나 위에서 선택하세요')
                      : t('수정할 내용을 입력하세요. 그대로 진행하려면 위 버튼을 누르세요')
                    : session?.artifactId && (kind === 'report' || kind === 'slides')
                      // The document is made: the next message changes it.
                      ? kind === 'slides'
                        ? t('수정할 내용을 입력하세요. 예: 3번 장을 표로 바꿔 주세요')
                        : t('수정할 내용을 입력하세요. 예: 2절을 더 짧게 써 주세요')
                      : phone && turnKind === 'report' ? t('보고서 주제를 입력하세요') : t(placeholders[turnKind])
            }
            aria-label={t('프롬프트 입력')}
            data-composer=""
            className={cn(
              'block resize-none overflow-y-hidden bg-transparent text-md leading-relaxed text-fg placeholder:text-faint focus:outline-none phone:text-[17px] phone:leading-[1.6]',
              'w-full px-4 pt-3.5 pb-1 phone:px-3 phone:pt-2.5',
            )}
          />

        {!isMedia && (
          <input
            ref={fileInput}
            type="file"
            multiple
            accept={ATTACH_ACCEPT}
            className="hidden"
            aria-label={t('파일 선택')}
            onChange={(e) => {
              const picked = Array.from(e.target.files ?? [])
              // Reset immediately so picking the same file twice still fires.
              e.target.value = ''
              void addFiles(picked)
            }}
          />
        )}

        {phone ? (
          <div className="relative flex items-center gap-0.5 px-1.5 pb-1.5" data-testid="composer-phone-row">
            {plusMenu}
            {makerChip || (
              <span className="flex min-w-0 shrink [&>fieldset>div]:min-w-0 [&>fieldset>div]:max-w-full [&>fieldset>div]:shrink [&_button]:max-w-full">{modelPicker('toolbar')}</span>
            )}
            <div className="ml-auto flex shrink-0 items-center gap-0.5">
              {contextGauge}
              {holdMicButton}
              {sendButton}
            </div>
          </div>
        ) : (
          <div className="flex items-center gap-1 px-2 pb-2">
            {plusMenu}
            {makerChip}
            {micButton}
            {voiceButton}
            <div className="ml-auto flex min-w-0 items-center gap-1">
              {contextGauge}
              {/* A narrow column (a document open beside it): the model's name shortens inside the box. */}
              {!makerChip && (
                <span className="flex min-w-0 shrink [&>fieldset>div]:min-w-0 [&>fieldset>div]:max-w-full [&>fieldset>div]:shrink [&_button]:max-w-full" data-testid="composer-model-slot">{modelPicker('toolbar')}</span>
              )}
              {sendButton}
            </div>
          </div>
        )}
      </div>
      {mediaError && (
        <p
          role="status"
          className="mt-2 flex items-start gap-2 rounded-card border border-danger/30 bg-danger/5 px-3 py-2 text-base text-danger"
        >
          <TriangleAlert size={14} className="mt-0.5 shrink-0" />
          <span className="min-w-0 flex-1">{mediaError}</span>
          <button onClick={clearMediaError} aria-label={t('닫기')} className="shrink-0">
            <X size={13} />
          </button>
        </p>
      )}
      {typedLength >= MESSAGE_WARN && (
        <p
          className={cn('mt-1 px-1 text-right text-xs', typedLength > MESSAGE_LIMIT ? 'text-danger' : 'text-faint')}
          aria-live="polite"
        >
          {`${typedLength.toLocaleString()} / ${MESSAGE_LIMIT.toLocaleString()}${t('자')}`}
          {typedLength > MESSAGE_LIMIT && ` · ${t('긴 자료는 「파일·사진 첨부」로 올리세요.')}`}
        </p>
      )}
      {secondSend && (
        <p role="status" className="mt-2 flex items-center gap-2 px-1 text-sm text-muted">
          <Loader2 size={13} className="shrink-0 animate-spin" />
          {t('이전 메시지를 보내는 중입니다.')}
        </p>
      )}
      {queuedSend && (
        <p role="status" className="mt-2 flex items-center gap-2 px-1 text-sm text-muted">
          <Loader2 size={13} className="shrink-0 animate-spin" />
          <span className="min-w-0 flex-1">
            {uploading
              ? t('첨부 파일을 모두 올리면 바로 보냅니다.')
              : adding !== null
                ? t('스킬 추가가 끝나면 바로 보냅니다.')
                : t('모델을 모두 불러오면 바로 보냅니다.')}
          </span>
          <button type="button" onClick={() => setQueuedSend(false)} className="shrink-0 underline">
            {t('취소')}
          </button>
        </p>
      )}
      {chatError && !pendingPrivacy && (
        <p
          role="alert"
          className="mt-2 flex items-start gap-2 rounded-card border border-danger/30 bg-danger/5 px-3 py-2 text-base text-danger"
        >
          <TriangleAlert size={14} className="mt-0.5 shrink-0" />
          <span className="min-w-0 flex-1">{chatError}</span>
          <button onClick={() => setChatError(null)} aria-label={t('닫기')} className="shrink-0">
            <X size={13} />
          </button>
        </p>
      )}
      {/* Keyboard hints mean nothing on a phone. */}
      <p className="mt-2 text-center text-xs text-faint phone:hidden">
        {`${t('Enter 전송, Shift+Enter 줄바꿈')}, ${isMac() ? 'Cmd' : 'Ctrl'}+/ ${t('단축키 보기')}`}
      </p>

      <Modal
        open={pendingPrivacy !== null}
        onClose={dismissPrivacyDecision}
        title={t('개인정보가 포함된 요청입니다')}
        description={t('외부 모델로 보내기 전에 처리 방법을 선택하세요. 감지된 개인정보는 화면에 표시하거나 기록하지 않습니다.')}
        width="max-w-xl"
        footer={
          <Button
            disabled={privacyRetrying}
            onClick={dismissPrivacyDecision}
          >
            {t('메시지 수정으로 돌아가기')}
          </Button>
        }
      >
        {pendingPrivacy && (
          <>
            {chatError && (
              <p role="alert" className="rounded-control bg-danger/10 px-3 py-2 text-sm text-danger">
                {chatError}
              </p>
            )}
            <div className="flex flex-wrap gap-1.5" aria-label={t('감지된 개인정보 유형')}>
              {pendingPrivacy.decision.findings.map((finding) => (
                <Badge key={`${finding.source}:${finding.category}`} tone="warn">
                  {t(SOURCE_LABEL[finding.source] ?? finding.source)} ·{' '}
                  {t(FINDING_LABEL[finding.category] ?? finding.category)} {finding.count}
                </Badge>
              ))}
            </div>
            {pendingPrivacy.decision.allowedActions.includes('route_strict_local') &&
              pendingPrivacy.decision.safeModels.length > 1 && (
                <label className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="text-muted">{t('전환할 내부 모델')}</span>
                  <Select
                    value={safePick ?? pendingPrivacy.decision.safeModels[0].id}
                    onChange={(e) => setSafeChoice({ token: pendingPrivacy.decision.decisionToken, id: e.target.value })}
                    disabled={privacyRetrying}
                    className="h-8 w-auto min-w-0 flex-1"
                  >
                    {pendingPrivacy.decision.safeModels.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.label}
                      </option>
                    ))}
                  </Select>
                </label>
              )}
            <div className="grid gap-2 sm:grid-cols-2">
              {pendingPrivacy.decision.allowedActions.includes('route_strict_local') && (
                <Button
                  variant="primary"
                  disabled={privacyRetrying}
                  onClick={() => {
                    setPrivacyRetrying(true)
                    void deliverChat(
                      pendingPrivacy.sessionId,
                      pendingPrivacy.text,
                      pendingPrivacy.attachments,
                      false,
                      pendingPrivacy.activatedSkillIds,
                      'route_strict_local',
                      pendingPrivacy.decision.decisionToken,
                      pendingPrivacy.restoreToken,
                      // The pick on this card; the first offered when none was made.
                      safePick ?? pendingPrivacy.decision.safeModels[0]?.id,
                    )
                      .catch(() => undefined)
                      .finally(() => setPrivacyRetrying(false))
                  }}
                >
                  {t('내부 모델로 전환')}
                </Button>
              )}
              <Button
                disabled={privacyRetrying}
                onClick={() => {
                  setPrivacyRetrying(true)
                  void deliverChat(
                    pendingPrivacy.sessionId,
                    pendingPrivacy.text,
                    pendingPrivacy.attachments,
                    pendingPrivacy.webSearch,
                    pendingPrivacy.activatedSkillIds,
                    'mask_external',
                    pendingPrivacy.decision.decisionToken,
                    pendingPrivacy.restoreToken,
                  )
                    .catch(() => undefined)
                    .finally(() => setPrivacyRetrying(false))
                }}
              >
                {t('개인정보를 가리고 기존 모델 사용')}
              </Button>
              {pendingPrivacy.decision.allowedActions.includes('send_raw_external') && (
                <Button
                  variant="danger"
                  disabled={privacyRetrying}
                  onClick={() => {
                    setPrivacyRetrying(true)
                    void deliverChat(
                      pendingPrivacy.sessionId,
                      pendingPrivacy.text,
                      pendingPrivacy.attachments,
                      pendingPrivacy.webSearch,
                      pendingPrivacy.activatedSkillIds,
                      'send_raw_external',
                      pendingPrivacy.decision.decisionToken,
                      pendingPrivacy.restoreToken,
                    )
                      .catch(() => undefined)
                      .finally(() => setPrivacyRetrying(false))
                  }}
                >
                  {t('원문 그대로 외부 모델로 전송')}
                </Button>
              )}
            </div>
            {pendingPrivacy.webSearch &&
              pendingPrivacy.decision.allowedActions.includes('route_strict_local') && (
                <p className="text-sm text-warn">
                  {t('내부 모델로 전환하면 이 요청에서는 웹 검색을 사용하지 않습니다.')}
                </p>
              )}
            {pendingPrivacy.decision.safeModels.length === 0 && (
              <p className="text-sm text-warn">
                {t('전환할 수 있는 내부 모델이 없습니다. 개인정보를 가리거나 내용을 수정하세요.')}
              </p>
            )}
          </>
        )}
      </Modal>

      <FileBoxPicker
        open={fileBoxOpen}
        onClose={() => setFileBoxOpen(false)}
        attached={attachments.map((file) => file.id)}
        // Already the person's: attached by id as they are, nothing uploaded again.
        onPick={(rows) =>
          setAttachments((current) => {
            activeRestoreToken.current = null
            const next = [...current, ...rows.filter((row) => !current.some((file) => file.id === row.id))]
            liveAttachments.current = next
            return next
          })
        }
      />
    </div>
  )
}
