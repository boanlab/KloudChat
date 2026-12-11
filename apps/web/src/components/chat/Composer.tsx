import {
  ArrowUp,
  AudioLines,
  AtSign,
  Boxes,
  Check,
  FileText,
  FolderOpen,
  ChevronLeft,
  ChevronRight,
  Gauge,
  Globe,
  Mic,
  Paperclip,
  Pencil,
  Plug,
  Loader2,
  Plus,
  ShieldCheck,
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
import { useMediaQuery } from '@/lib/useMediaQuery'
import { useNavigate } from 'react-router-dom'
import { agentStartKind, distinctAgents, kindMeta } from '@/lib/kinds'
import { Badge, Button, Dropdown, MenuItem, MenuLabel, MenuSeparator, Modal, Select } from '@/components/ui'
import { cn } from '@/lib/utils'
import { modelDrawsFigure } from '@/lib/figureRoute'
import { ChatSendRecoveryError, FIGURE_STYLES, composerKey, effectiveModelId, startingRoutingMode, useStore } from '@/store/useStore'
import { isSuperMode, STRICT_START_HINT, strictStartReason } from '@/lib/superAgent'
import { offersReasoning, reasoningSteerable } from '@/lib/reasoning'
import type {
  ModelInfo, PrivacyAction, ReportOutput, SessionKind, Skill, SlidesOutput, WebSearchMode,
} from '@/types'
import { servedAspect, servedAspects } from '@/lib/aspects'
import { ContextGauge } from './ContextGauge'
import { ModelPicker } from './ModelPicker'
import { VoicePanel } from './VoicePanel'
import { setVoiceMode, useVoiceMode, voiceModeOn } from '@/lib/voiceSession'
import { ReasoningChip } from './ReasoningChip'
import { SharedBotItems } from './SharedBotItems'
import { useFileDrop, usePasteFiles } from '@/lib/useFileDrop'
import { useT } from '@/lib/useT'
import { askAboutEdits, hasOfficeEditor, LeaveCancelled } from '@/lib/officeGuard'
import { isListed } from '@/lib/listed'
import { runsOnServer } from '@/lib/serverSkills'
import { isWatching, mediaPreflight } from '@/lib/media'
import { isReading, ocrNote, useOcrProgress } from '@/lib/ocr'
import { ATTACH_ACCEPT, attachRefusal } from '@/lib/attachable'
import { isImeKey } from '@/lib/ime'
import { useBlankDocument } from '@/lib/useBlankDocument'
import { useBlankSheet } from '@/lib/useBlankSheet'

/** Shown when a send timed out at the gateway: the turn may be running on the server. */
/** Whether the conversation's last turn is a failed one the thread itself shows (box and retry). */
function threadHoldsFailedTurn(sessionId: string): boolean {
  const last = useStore.getState().sessions.find((c) => c.id === sessionId)?.messages.at(-1)
  return Boolean(last && (last.error || last.failure))
}

const GATEWAY_NOTICE =
  '응답이 늦어 연결이 끊겼습니다. 답이 진행 중이면 이 대화에 이어서 표시됩니다.'

/** The prompt box grows to this height, then scrolls. */
const COMPOSER_MAX_PX = 280
/** A press on the phone's mic held this long is push to talk; shorter is a tap. */
const HOLD_MS = 300
// Chip ×: a 24px target that keeps the chip's height.
const chipRemove = '-my-1 -mr-1 grid size-6 shrink-0 place-items-center rounded-control text-faint hover:text-fg'

const placeholders: Record<SessionKind, string> = {
  chat: '무엇이든 물어보세요',
  report: '보고서 주제와 넣고 싶은 절을 적으세요',
  slides: '발표 주제와 시간을 적으세요',
  image: '만들고 싶은 이미지를 설명하세요',
  av: '만들고 싶은 동영상이나 오디오를 설명하세요',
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
const VIDEO_DURATIONS = [4, 6, 8, 10]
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

/** Chip selector for the image and a/v option bars. */
function OptionGroup<T extends string | number>({
  label,
  value,
  options,
  groups,
  onChange,
  format,
  describe,
}: {
  label: string
  value: T
  options: readonly T[]
  /** Headed sections in place of `options`, a rule between them. */
  groups?: readonly { label?: string; options: readonly T[] }[]
  onChange: (v: T) => void
  format?: (v: T) => string
  /** A short line under each choice in the menu. */
  describe?: (v: T) => string | undefined
}) {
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
      {(groups ?? [{ options }]).map((group, index) => (
        <Fragment key={group.label ?? index}>
          {index > 0 && <MenuSeparator />}
          {group.label && <MenuLabel>{format ? format(group.label as T) : group.label}</MenuLabel>}
          {group.options.map((o) => (
            <MenuItem key={String(o)} onClick={() => onChange(o)} checked={o === value} hint={describe?.(o)}>
              {format ? format(o) : String(o)}
            </MenuItem>
          ))}
        </Fragment>
      ))}
    </Dropdown>
  )
}

/** A report's or deck's file: the web report or an HWP or Word file the report screen writes;
 *  the deck screen's deck or a PowerPoint file in its editor beside a chat. */
const OUTPUTS = {
  report: [
    { value: 'web', label: '웹 보고서' },
    { value: 'hwp', label: '한글' },
    { value: 'docx', label: 'Word' },
  ],
  slides: [
    { value: 'deck', label: '웹 슬라이드' },
    { value: 'pptx', label: 'PowerPoint' },
  ],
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
          title={t('입력 없이 빈 문서를 편집기에 엽니다')}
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
        label={t('비율')}
        value={servedAspect(imageOptions.aspect, model)}
        options={offered}
        onChange={(v) => setImageOptions({ aspect: v })}
      />
      <OptionGroup
        label={t('스타일')}
        value={imageOptions.style}
        options={STYLES}
        groups={STYLE_GROUPS}
        onChange={(v) => setImageOptions({ style: v })}
        format={(v) => t(styleLabel(v))}
      />
      <OptionGroup
        label={t('글자')}
        value={imageOptions.labels}
        options={LABELS.map((row) => row.id)}
        onChange={(v) => setImageOptions({ labels: v })}
        format={(v) => t(LABELS.find((row) => row.id === v)?.label ?? v)}
      />
    </>
  )
}

/** Nearest (resolution, sound) shape this model prices, or null; resolution outranks sound. */
function servedVideoShape(
  rates: Record<string, number>,
  resolution: '720p' | '1080p',
  withAudio: boolean,
): { resolution: '720p' | '1080p'; withAudio: boolean } | null {
  const keys = Object.keys(rates)
  if (keys.length === 0) return null
  const wanted = `${resolution}:${withAudio ? 'sound' : 'silent'}`
  const key =
    keys.find((candidate) => candidate === wanted) ??
    keys.find((candidate) => candidate.startsWith(`${resolution}:`)) ??
    keys.find((candidate) => candidate.endsWith(withAudio ? ':sound' : ':silent')) ??
    [...keys].sort((left, right) => rates[left] - rates[right])[0]
  const [served, sound] = key.split(':')
  return { resolution: served as '720p' | '1080p', withAudio: sound === 'sound' }
}

/** Video and audio option chips; `mode` decides which apply. */
function AvOptions() {
  const t = useT()
  const { avOptions, setAvOptions, models, modelByKind } = useStore()
  const audio = avOptions.mode === 'audio'
  const avModel = models.find((m) => m.id === modelByKind.av)
  const hasVideoModel = models.some((m) => m.kinds.includes('av') && m.modality === 'video')
  const shapedFor = useRef<string | null>(null)
  // Model change snaps the chips to a priced shape; later picks stand.
  useEffect(() => {
    if (audio || !avModel) return
    if (avModel.modality !== 'video') {
      if (hasVideoModel) setAvOptions({ mode: 'video' })
      return
    }
    if (shapedFor.current === avModel.id) return
    shapedFor.current = avModel.id
    const shape = servedVideoShape(
      avModel.creditPerSecond ?? {},
      avOptions.resolution,
      avOptions.withAudio,
    )
    if (!shape) return
    if (shape.resolution === avOptions.resolution && shape.withAudio === avOptions.withAudio) {
      return
    }
    setAvOptions(shape)
  }, [audio, avModel, hasVideoModel, avOptions.resolution, avOptions.withAudio, setAvOptions])
  return (
    <>
      <OptionGroup
        label={t('종류')}
        value={avOptions.mode}
        options={['video', 'audio'] as const}
        onChange={(v) => setAvOptions({ mode: v, durationSec: v === 'audio' ? 30 : 4 })}
        format={(v) => (v === 'audio' ? t('오디오') : t('동영상'))}
      />
      {audio ? (
        <>
          <OptionGroup
            label={t('유형')}
            value={avOptions.audioKind}
            options={AUDIO_KINDS}
            onChange={(v) => setAvOptions({ audioKind: v })}
            format={(v) => t(AUDIO_KIND_LABEL[v])}
          />
          {avOptions.audioKind === 'narration' && (
            <OptionGroup
              label={t('목소리')}
              value={voiceFor(avModel, avOptions.voice)}
              options={voicesOf(avModel)}
              onChange={(v) => setAvOptions({ voice: v })}
              describe={(v) => (VOICE_TONE[v] ? t(VOICE_TONE[v]) : undefined)}
            />
          )}
        </>
      ) : (
        <>
          <OptionGroup
            label={t('비율')}
            value={avOptions.aspect}
            options={['16:9', '9:16', '1:1']}
            onChange={(v) => setAvOptions({ aspect: v })}
          />
          <OptionGroup
            label={t('해상도')}
            value={avOptions.resolution}
            options={['720p', '1080p'] as const}
            onChange={(v) => setAvOptions({ resolution: v })}
          />
          <OptionGroup
            label={t('소리')}
            value={avOptions.withAudio ? t('있음') : t('없음')}
            options={[t('없음'), t('있음')]}
            onChange={(v) => setAvOptions({ withAudio: v === t('있음') })}
          />
        </>
      )}
      <OptionGroup
        label={t('길이')}
        value={avOptions.durationSec}
        options={audio ? AUDIO_DURATIONS : VIDEO_DURATIONS}
        onChange={(v) => setAvOptions({ durationSec: v })}
        format={(v) => t.n('{n}초', v)}
      />
    </>
  )
}

/** What the 「+」 menu shows: its list, or one tool's own choices in its place. */
type PlusView = 'main' | 'skills' | 'web' | 'connectors' | 'agents'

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

// These module caches survive remounts, but must never survive an account change.
useStore.subscribe((state, previous) => {
  if (state.accountEpoch === previous.accountEpoch && state.user?.id === previous.user?.id) return
  carriedComposer = null
  editBackups.clear()
  draftStore.clear()
})

const FILL_EVENT = 'kloudchat:fill-composer'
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

/** Puts `text` in the composer in place of what is there, without sending it. */
export function fillComposer(text: string) {
  window.dispatchEvent(new CustomEvent(FILL_EVENT, { detail: text }))
}

export function hasUnsentDraft(sessionId: string) {
  return !!draftStore.get(sessionId)?.trim()
}

/** A video at or above this estimate asks once before it is made. */
const VIDEO_CONFIRM_CREDITS = 100_000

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
  const isMedia = kind === 'image' || kind === 'av'
  const canWebSearch = kind === 'chat' || kind === 'report' || kind === 'slides'
  const messageEdit = useStore((s) => s.messageEdit)
  const accountEpoch = useStore((s) => s.accountEpoch)
  const clearMessageEdit = useStore((s) => s.clearMessageEdit)
  const setMessageEditBusy = useStore((s) => s.setMessageEditBusy)
  const forkBeforeMessage = useStore((s) => s.forkBeforeMessage)
  const editing = kind === 'chat' && messageEdit?.sessionId === sessionId ? messageEdit : null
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
  useEffect(() => {
    const fill = (event: Event) => {
      const text = (event as CustomEvent<string>).detail
      if (typeof text !== 'string' || editing) return
      activeRestoreToken.current = null
      liveValue.current = text
      draftStore.set(draftKey, text)
      setValue(text)
      ref.current?.focus()
      pendingSelection.current = [text.length, text.length]
    }
    window.addEventListener(FILL_EVENT, fill)
    return () => window.removeEventListener(FILL_EVENT, fill)
  }, [draftKey, editing])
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
  const phone = useMediaQuery('(pointer: coarse) and (max-width: 64rem), (max-width: 40rem)')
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
  }, [composerRestore, sessionId, setComposerRestore])

  const [ownUploading, setUploading] = useState(false)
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
          ? t('들린 말이 없습니다. 마이크 가까이에서 다시 말해 보세요.')
          : errorMessage(err, t('받아쓰지 못했습니다. 잠시 뒤 다시 시도하세요.')),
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
    if (voiceModeOn() || recorder.current) return
    setChatError(null)
    try {
      recorder.current = await startWavRecording({
        maxMs: DICTATION_MAX_MS,
        // Out of time: what was said so far is written out, as if the button were pressed.
        onLimit: () => void stopRecordingRef.current(),
      })
      setRecording(true)
    } catch (err) {
      const why = micFailure(err)
      setChatError(
        why === 'missing'
          ? t('마이크를 찾지 못했습니다. 마이크 연결을 확인해 주세요.')
          : why === 'failed'
            ? t('마이크를 열지 못했습니다. 잠시 뒤 다시 시도하세요.')
            : t('마이크를 쓸 수 없습니다. 브라우저의 마이크 권한을 확인해 주세요.'),
      )
    }
  }
  // Leaving the page mid-recording lets the microphone go.
  useEffect(
    () => () => {
      recorder.current?.cancel()
      recorder.current = null
    },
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
    // Fills the box; never sends.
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
  // Built from live refs: `onSession` callbacks fire after the arming render.
  const heldComposer = (id: string) => ({
    sessionId: id,
    value: liveValue.current,
    attachments: liveAttachments.current,
    activatedSkillIds: liveActivatedSkillIds.current,
    webSearchMode: liveWebSearchMode.current,
  })
  const restoreComposer = (held: ComposerSnapshot) => {
    liveValue.current = held.value
    liveAttachments.current = held.attachments
    liveActivatedSkillIds.current = held.activatedSkillIds
    setValue(held.value)
    setAttachments(held.attachments)
    setActivatedSkillIds(held.activatedSkillIds)
    setWebSearchMode(held.webSearchMode)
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
      setWebSearchMode(held.webSearchMode)
      return
    }
    // Standing skills return with the conversation; read once, later changes hydrated below.
    const standing = sessionId
      ? useStore.getState().sessions.find((c) => c.id === sessionId)?.skillIds ?? []
      : []
    liveActivatedSkillIds.current = standing
    setActivatedSkillIds(standing)
    liveAttachments.current = []
    setAttachments([])
    setWebSearchMode('auto')
  }, [sessionId, kind, messageEdit?.sessionId, accountEpoch])
  // Declared after the scope reset above: effects run in order, so a hand-off arriving with a
  // navigation is taken after the new scope's reset, not wiped by it.
  useEffect(() => {
    if (!pendingAttachment) return
    // Media surfaces take no attachments; drop it rather than leave it for the next chat turn.
    if (isMedia) {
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
  }, [isMedia, pendingAttachment, setPendingAttachment])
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
    jobs,
    uploadFile,
    newSession,
    setSessionSkills,
    setSessionRoutingMode,
    setSessionReasoning,
    reasoningPick,
    setReasoningPick,
    superAgent,
    defaultRouting,
    skillStore,
    skillStoreLoaded,
    loadSkillStore,
    installSkill,
    generateImages,
    generateAudio,
    generateVideo,
    avOptions,
    mediaError,
    clearMediaError,
    user,
    imageEdit,
    setImageEdit,
    editImage,
  } = useStore()

  const project = projects.find((p) => p.id === projectId)
  const effectiveSessionId = sessionId ?? reusableSessionId
  // 「이미지 고치기」 put a picture here: the next send changes it (`editImage`)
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
  const reportFile = kind === 'report' ? formOutput ?? output ?? detectedOutput : null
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
  const model = models.find(
    (candidate) => candidate.id === effectiveModelId(session, kind, agents, modelByKind),
  )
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
  const webSearchChip = canWebSearch &&
    (searchBlocked || searchAsks ? webSearch : webSearchMode !== 'auto')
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
      return runsOnServer(skill) ? null : t('이 화면에서는 도구가 필요한 스킬을 실행할 수 없습니다.')
    }
    if (!model?.supportsTools) {
      return t('선택한 모델이 도구 호출을 지원하지 않습니다.')
    }
    if (agentToolAllowlist !== undefined && agentToolAllowlist !== null) {
      const denied = skill.requiredTools.filter((name) => !agentToolAllowlist.includes(name))
      if (denied.length > 0) {
        return t('에이전트가 필수 도구를 허용하지 않습니다: {tools}').replace(
          '{tools}',
          denied.join(', '),
        )
      }
    }
    if (skill.requiredTools.includes('web_search') && !effectiveWebSearch) {
      return searchBlocked || searchAsks
        ? t('strict-local 모델은 웹 검색 도구를 쓸 수 없습니다.')
        : t('먼저 웹 검색을 켜야 합니다.')
    }
    const unavailable = skill.requiredTools.filter((name) => {
      if (name === 'search_knowledge') return !sessionAgent?.hasKnowledge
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
      ? t('서버가 쓰기 전후에 계산·검사합니다')
      : null
  const activeSkills = activatedSkillIds
    .map((id) => usableSkills.find((skill) => skill.id === id))
    .filter(
      (skill): skill is Skill =>
        skill !== undefined && skillUnavailableReason(skill) === null,
    )
    .slice(0, 3)
  const autoActive =
    kind === 'chat' && (session?.routingMode === 'auto' || session?.routingMode === 'auto_quality')
  const autoBypassPreview =
    autoActive &&
    Boolean(
      project ||
        sessionAgent ||
        attachments.length > 0 ||
        (effectiveWebSearch && webSearchMode === 'on') ||
        activeSkills.length > 0,
    )
  // Empty `kinds` = every surface; an own copy and its catalogue original shown once.
  const pickableAgents = distinctAgents(agents.filter((a) => a.enabled), user?.id)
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
  // Per picture, per second by (resolution, sound), or per call — never `creditCost` (per 1k tokens).
  const videoRate =
    model?.creditPerSecond?.[`${avOptions.resolution}:${avOptions.withAudio ? 'sound' : 'silent'}`]
  // The submit endpoint refuses shapes the model does not price (Sora has no silent price).
  const unsupportedVideo =
    kind === 'av' && avOptions.mode === 'video' && videoRate === undefined
  const estimate = isMedia
    ? kind === 'image'
      ? (model?.creditPerImage ?? 0)
      : avOptions.mode === 'video'
        ? (videoRate ?? 0) * avOptions.durationSec
        : (model?.creditPerCall ?? model?.creditCost ?? 0)
    : 0
  // A narration model priced by tokens has no figure to show before it has run.
  const tokenPricedAudio =
    kind === 'av' && avOptions.mode !== 'video' && !model?.creditPerCall && (model?.creditCost ?? 0) > 0
  const jobRunning = jobs.some(
    (j) => j.sessionId === sessionId && (j.status === 'running' || j.status === 'queued'),
  )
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
  const busy = isMedia ? jobRunning : streaming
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
  /** A send is on its way and its turn has not shown yet: a second Enter waits for it. */
  const submitting = useRef(false)
  // A costly video asks once: the estimate the user was shown, then the next send goes.
  const [costAsk, setCostAsk] = useState<number | null>(null)
  const [secondSend, setSecondSend] = useState(false)
  useEffect(() => {
    if (busy) submitting.current = false
  }, [busy])
  /** The server took the first turn: the box empties before its state is carried over. */
  const releaseStart = () => {
    if (!holdingStart.current) return
    holdingStart.current = false
    liveValue.current = ''
    liveAttachments.current = []
    livePasted.current = []
    draftStore.set(draftKeyFor(null, kind), '')
    setValue('')
    setAttachments([])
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
          releaseStart()
          carriedComposer = heldComposer(id)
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
          ? t('새 대화에 전송 기록이 있습니다. 저장된 답변을 확인한 뒤 다시 시도하세요.')
          : t('전송 상태를 확인하지 못했습니다. 새 대화를 새로고침해 확인한 뒤 다시 시도하세요.'))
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
      const notice =
        errorCode(error) === 'auto_quality_model_required'
          ? t('Auto에 사용할 품질 모델을 다시 선택하세요. 초안과 첨부 파일은 그대로 보관했습니다.')
          : withRetryWait(refusalSentence(errorCode(error), t) ??
            errorMessage(error, t('요청을 전송하지 못했습니다. 잠시 후 다시 시도하세요.')), error, t)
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
      const most = Math.max(72, Math.min(COMPOSER_MAX_PX, Math.round(window.innerHeight * 0.25)))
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
          // Says why (too large, unsupported, offline) and whether trying again can help.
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
      setChatError(t('질문은 200,000자까지 보낼 수 있습니다. 긴 자료는 「파일·사진 첨부」로 올리세요.'))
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
    if (startPending || !text || busy || composing.current || modelSelectionPending || unsupportedVideo || uploading || editSending.current || pendingPrivacy) return
    if (kind === 'av' && avOptions.mode === 'video' && estimate >= VIDEO_CONFIRM_CREDITS && costAsk !== estimate) {
      setCostAsk(estimate)
      return
    }
    if (costAsk !== null) setCostAsk(null)
    if (!editing && (kind === 'chat' || kind === 'report' || kind === 'slides' || kind === 'sheet') && !editsChecked && hasOfficeEditor(sessionId)) {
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
            if (!cloned) throw new Error(t('첨부 파일을 복제하지 못했습니다. 다시 시도하세요.'))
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
          setChatError(errorMessage(error, t('수정한 메시지를 전송하지 못했습니다. 다시 시도하세요.')))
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
    activeRestoreToken.current = kind === 'chat' ? restoreToken : null
    // In a conversation the box empties at once; a new one keeps the text read-only until the server takes the turn. Skills stay on.
    const startSettled = () => {
      holdingStart.current = false
      submitting.current = false
      setStartPending(false)
    }
    submitting.current = true
    // No sign of the turn after 15 s: reload the conversation from the server.
    const resyncFrom = sessionId
    window.setTimeout(() => {
      if (!submitting.current) return
      submitting.current = false
      if (resyncFrom) void useStore.getState().openSession(resyncFrom)
    }, 15_000)
    if (sessionId) {
      liveValue.current = ''
      liveAttachments.current = []
      livePasted.current = []
      setValue('')
      setAttachments([])
      setPasted([])
    } else {
      holdingStart.current = true
      setStartPending(true)
    }
    if (editSource && sessionId) {
      // Not streamed, like a picture: `editImage` writes both halves from one call.
      void editImage(sessionId, text, editSource).finally(startSettled)
      return
    }
    if (kind === 'av' && avOptions.mode === 'video') {
      // Video is a job; the card tracks it.
      void generateVideo(sessionId, text, {
        projectId,
        onSession: (id) => {
          releaseStart()
          navigate(`/s/${id}`, { replace: true })
        },
      }).finally(startSettled)
      return
    }
    if (kind === 'av' && avOptions.mode === 'audio') {
      // Audio returns inside its call; only video becomes a job.
      void generateAudio(sessionId, text, {
        projectId,
        onSession: (id) => {
          releaseStart()
          navigate(`/s/${id}`, { replace: true })
        },
      }).finally(startSettled)
      return
    }
    if (kind === 'image') {
      // Not streamed: `generateImages` writes both halves from one call.
      void generateImages(sessionId, text, {
        projectId,
        onSession: (id) => {
          releaseStart()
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
        setNotice(t('문서는 문서 화면의 기본 모델 {model}로 씁니다.').replace('{model}', next.label))
      }
    }
    // The skills on go along to the document, those that work there; the rest are named.
    const skillsFor = (target: SessionKind) => {
      surfaceModel(target)
      const fits = activeSkills.filter((s) => (s.kinds.length === 0 || s.kinds.includes(target)) && s.requiredTools.length === 0)
      const left = activeSkills.filter((s) => !fits.includes(s))
      if (left.length) {
        setNotice(t('이 화면에서는 쓸 수 없어 빼고 넘깁니다: {skills}').replace('{skills}', left.map((s) => s.name).join(', ')))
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
          error: errorMessage(error, t('문서로 넘기지 못했습니다. 다시 시도하세요.')),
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
          carriedComposer = heldComposer(id)
          navigate(`/s/${id}`, { replace: !sessionId })
        },
      }).finally(startSettled).catch((error: unknown) => {
        const freshnessRefusal = errorCode(error) === 'freshness_verification_unavailable'
        setComposerRestore({
          sessionId: freshnessRefusal ? landedHandoffSessionId : sessionId,
          value: text,
          attachments: sentAttachments,
          activatedSkillIds: sentSkillIds,
          error: freshnessRefusal ? refusalSentence(errorCode(error), t) ?? '' : '',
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
      // a file picked beside the surface chips; else the server reads the request
      // PowerPoint for a deck is the same send: the server makes the blank file the turn fills.
      outputFormat: !fresh ? undefined
        : kind === 'report' ? (formOutput as ReportOutput | null) ?? (output as ReportOutput | null) ?? undefined
          : kind === 'slides' && (formOutput || (output ?? detectedOutput) === 'pptx') ? 'pptx' : undefined,
      // Sending from /new/:kind creates a session; the URL has to follow it.
      onSession: (id) => {
        landedSessionId = id
        releaseStart()
        carriedComposer = heldComposer(id)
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
          error:
            errorCode(error) === 'freshness_verification_unavailable'
              ? refusalSentence(errorCode(error), t) ?? ''
              : '',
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
    livePasted.current = []
    setPasted([])
  }, [sessionId, kind])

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
    if (!voiceMode || !recorder.current) return
    recorder.current.cancel()
    recorder.current = null
    setRecording(false)
  }, [voiceMode])
  const defaultAudio = useStore((s) => s.avModelByMode.audio)
  const voiceModel =
    models.find((m) => m.id === defaultAudio && m.speechEndpoint && m.strictLocal && m.dataBoundary === 'self_hosted') ??
    models.find((m) => m.speechEndpoint && m.strictLocal && m.dataBoundary === 'self_hosted' && m.kinds.includes('av'))
  const canVoice = canRecord && !!voiceModel && kind === 'chat'
  // Everything but dictation, model and send sits behind 「+」; active options show as chips.
  // Offered before any skill is added, so a new account can find them from here.
  const showSkills = !isMedia
  // On a phone the microphone moves into 「+」 unless it is recording.
  const micInMenu = phone && canRecord && !recording && !transcribing
  const voiceInMenu = phone && canVoice && !voiceMode
  const hasTools =
    !isMedia || showSkills || canWebSearch || usableConnectors.length > 0 ||
    menuAgents.length > 0 || micInMenu || voiceInMenu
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
    auto: t('최신 사실이나 날씨를 물으면 찾아봅니다'),
    on: t('매번 웹에서 찾아봅니다'),
    off: t('웹을 찾아보지 않습니다'),
  }
  const back = (title: string) => (
    <>
      <ToolItem back icon={<ChevronLeft size={15} />} onClick={() => openPlusView('main')}>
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
      className={plusView === 'main' ? 'min-w-64' : 'min-w-72'}
      trigger={({ open }) => (
        <button
          type="button"
          aria-label={t('도구')}
          title={t('파일·스킬·웹 검색·MCP 서버·에이전트')}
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
                {t('파일함에서 고르기')}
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
            {usableConnectors.length > 0 && (
              <ToolItem
                icon={<Plug size={15} />}
                label={
                  activeConnectors.length
                    ? t.n('MCP 서버 {n}개', activeConnectors.length)
                    : t('MCP 서버')
                }
                submenu
                hint={activeConnectors.length ? String(activeConnectors.length) : undefined}
                onClick={() => openPlusView('connectors')}
              >
                {t('MCP 서버')}
              </ToolItem>
            )}
            {(menuAgents.length > 0 || !isMedia) && (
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
            {micInMenu && (
              <ToolItem
                icon={<Mic size={15} />}
                label={t('말로 쓰기')}
                onClick={() => {
                  closePlus()
                  void startRecording()
                }}
              >
                {t('말로 쓰기')}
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
                {usableSkills.length === 0 ? t('아직 추가한 스킬이 없습니다.') : t('맞는 스킬이 없습니다.')}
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
                      ? t('이 프로젝트 스킬')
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
                <p className="px-2.5 pt-1.5 pb-0.5 text-xs text-faint">{t('공식 스킬 · 고르면 내 스킬에 추가됩니다')}</p>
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
            {back(t('웹 검색'))}
            {searchBlocked && (
              <p className="px-2.5 pb-1.5 text-xs text-warn">
                {t('이 모델은 외부에 연결하지 않아 웹 검색을 쓸 수 없습니다')}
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
            {back(t('MCP 서버'))}
            {/* Account-wide, unlike the per-turn controls beside it. */}
            <p className="px-2.5 pb-1.5 text-xs text-faint">
              {t('계정 전체 설정입니다. 여기서 끄면 모든 대화에서 꺼집니다.')}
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
              {t('MCP 서버 관리')}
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
            {!isMedia && <SharedBotItems withLabel={firstShared < 0} onPick={closePlus} />}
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
  /** On a phone with nothing to send, the send button's place holds the microphone. */
  const micInSendSlot = phone && canRecord && !voiceMode && !streaming && !editing &&
    !value.trim() && !pasted.length
  const micButton = canRecord && (!phone || recording || transcribing) && !micInSendSlot && (
    <button
      onClick={() => void (recording ? stopRecording() : startRecording())}
      disabled={transcribing}
      className={cn(
        'grid size-9 shrink-0 place-items-center rounded-control transition-colors hover:bg-elevated hover:text-fg',
        recording ? 'text-danger' : 'text-muted',
      )}
      aria-label={recording ? t('녹음 끝내기') : t('말로 쓰기')}
      aria-pressed={recording}
      title={
        recording
          ? t('누르면 녹음을 끝내고 받아씁니다')
          : `${t('마이크로 말하면 글로 받아 적습니다. 보내기 전에 고칠 수 있습니다')} (${isMac() ? '⌘' : 'Ctrl'}+Shift+M)`
      }
    >
      {transcribing ? (
        <Loader2 size={16} className="animate-spin" />
      ) : (
        <Mic size={16} className={recording ? 'animate-pulse' : undefined} />
      )}
    </button>
  )
  const holdMicButton = micInSendSlot && (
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
        // The send button's size and shape: the root font already makes it a full touch target on a phone.
        'grid size-9 shrink-0 touch-none select-none place-items-center rounded-full transition-colors [-webkit-touch-callout:none]',
        recording ? 'bg-danger text-white' : 'bg-accent text-accent-fg',
        holding && 'ring-4 ring-danger/25',
      )}
      aria-label={recording ? t('녹음 끝내기') : t('말로 쓰기')}
      aria-pressed={recording}
      data-testid="phone-mic"
      title={t('누르고 있는 동안 말하고, 손을 떼면 받아 적습니다. 짧게 누르면 다시 누를 때까지 듣습니다')}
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
      aria-label={voiceMode ? t('음성 대화 끝내기') : t('음성 대화')}
      aria-pressed={voiceMode}
      data-testid="voice-chat-button"
      title={t('말로 묻고 답을 소리로 듣습니다')}
    >
      <AudioLines size={16} />
    </button>
  )
  // Why a strict-local start is strict (project policy, saved default, admin start); not shown for a pick made here.
  const unsentStart = !session ||
    (session.messages.length === 0 && !session.messageCount && session.routingMode === 'super_strict')
  const startReason = fresh && unsentStart
    ? strictStartReason({
        kind,
        agentModel: session?.agentId
          ? agents.find((agent) => agent.id === session.agentId)?.model ?? 'unknown'
          : null,
        superAgent,
        homePick: user?.preferences.modelByKind?.[kind],
        defaultRouting,
        projectId: session?.projectId ?? projectId,
      })
    : null
  const strictHint = startReason ? t(STRICT_START_HINT[startReason]) : null
  const strictHintId = `strict-start-hint-${kind}`
  const modelPicker = (
    <fieldset disabled={!!editing} className="contents">
    <ModelPicker
      key={editing ? 'editing' : 'normal'}
      kind={kind}
      sessionId={sessionId ?? reusableSessionId}
      projectId={projectId}
      modality={kind === 'av' ? (avOptions.mode === 'video' ? 'video' : 'audio') : undefined}
      homePick={startPick}
      onEnableAuto={async (mode) => {
        setChatError(null)
        try {
          let id = sessionId ?? reusableSessionId
          if (!id) {
            // the entry goes with this conversation only: the saved default is left alone
            id = await newSession(kind, { projectId, routingMode: mode })
            carriedComposer = heldComposer(id)
            setReusableSessionId(id)
            navigate(`/s/${id}`, { replace: true })
          } else {
            await setSessionRoutingMode(id, mode)
          }
        } catch (error) {
          setChatError(
            refusalSentence(errorCode(error), t) ??
              errorMessage(error, t('Super Agent로 바꾸지 못했습니다. 잠시 후 다시 시도하세요.')),
          )
        }
      }}
      onStartWithModel={async (model) => {
        setChatError(null)
        try {
          // a model picked before the conversation exists starts it, held in the browser like
          // a Super Agent pick; the saved default is left alone
          const id = await newSession(kind, { projectId, routingMode: 'manual', model })
          carriedComposer = heldComposer(id)
          setReusableSessionId(id)
          navigate(`/s/${id}`, { replace: true })
        } catch (error) {
          if (error instanceof LeaveCancelled) return
          setChatError(errorMessage(error, t('모델을 바꾸지 못했습니다. 잠시 후 다시 시도하세요.')))
        }
      }}
      describedBy={strictHint ? strictHintId : undefined}
      onBusyChange={setModelSelectionPending}
    />
    </fieldset>
  )
  // The reasoning chip: the conversation's, else the home screen's pick for the next one.
  const laneMode = session?.routingMode ?? (offersReasoning(kind)
    ? startingRoutingMode({ superAgent, user, defaultRouting, agents }, kind, null, projectId)
    : undefined)
  const reasoningChip = offersReasoning(kind) && !isMedia ? (
    <ReasoningChip
      value={session ? session.reasoningMode ?? 'auto' : reasoningPick[kind] ?? 'auto'}
      onChange={(mode) => {
        if (session) void setSessionReasoning(session.id, mode)
        else setReasoningPick(kind, mode)
      }}
      lane={isSuperMode(laneMode) ? 'super' : 'manual'}
      steerable={reasoningSteerable(laneMode, model)}
      disabled={!!editing}
    />
  ) : null
  const contextGauge = (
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
      disabled={(!value.trim() && !pasted.length && !streaming) || typedLength > MESSAGE_LIMIT || modelSelectionPending || editPending || startPending || queuedSend || !!pendingPrivacy}
      className={cn(
        'grid size-9 shrink-0 place-items-center rounded-full transition-colors',
        streaming
          ? 'bg-elevated text-fg'
          : 'bg-accent text-accent-fg hover:bg-accent-hover disabled:bg-elevated disabled:text-faint',
      )}
      aria-label={streaming ? t('중지') : editing ? t('수정 후 다시 보내기') : t('전송')}
      title={
        streaming
          ? t('생성을 멈춥니다')
          : startPending
            ? t('보내는 중…')
          : modelSelectionPending
            ? t('모델 설정 저장 중…')
          : !value.trim() && !pasted.length
            ? t('보낼 내용을 먼저 입력하세요')
          : typedLength > MESSAGE_LIMIT
            ? t('질문은 200,000자까지 보낼 수 있습니다. 긴 자료는 「파일·사진 첨부」로 올리세요.')
            : unsupportedVideo
              ? t('이 모델은 이 조합을 만들지 않습니다')
              : uploading
                ? t('첨부를 올리는 중입니다. 다 올리면 보낼 수 있습니다')
                : awaitingModels
                  ? t('모델을 불러오는 중입니다. 불러오면 보낼 수 있습니다')
                  : readingAttachment
                    ? t('첨부 글자를 읽는 중입니다({done}/{total}쪽). 지금 보내면 읽은 쪽까지만 씁니다')
                        .replace('{done}', String(readingAttachment.ocrDone ?? 0))
                        .replace('{total}', String(readingAttachment.ocrTotal ?? 0))
                    : t('Enter로도 보낼 수 있습니다')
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
              <span className="font-medium">{t('고칠 이미지')}</span>
              <span className="text-faint"> · {editSource.name}</span>
            </span>
            <Button size="icon" variant="ghost" title={t('고치기 취소')} aria-label={t('고치기 취소')}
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
          activeSkills.length > 0 ||
          autoBypassPreview) && (
          <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-3 py-2">
            {autoBypassPreview && (
              <Badge tone="warn" className="max-w-full whitespace-normal!">
                <Gauge size={11} />
                {session?.routingMode === 'auto_quality'
                  ? t('Auto · 품질 우선 · 이번 요청은 기능 사용으로 현재 모델 유지')
                  : t('Auto · 이번 요청은 기능 사용으로 품질 모델 유지')}
              </Badge>
            )}
            {webSearchChip &&
              (searchBlocked ? (
                <Badge tone="warn">
                  <Globe size={11} />
                  {t('웹 검색 안 함 · 이 모델은 외부에 연결하지 않습니다')}
                </Badge>
              ) : searchAsks ? (
                // strict-local: the model may ask; only queries would leave, after the card
                <Badge tone="accent" title={t('검색이 필요하면 밖으로 나갈 검색어를 보여 주고 묻습니다. 자료 내용은 보내지 않습니다.')}>
                  <Globe size={11} />
                  {strictLocalWebSearch === 'allow'
                    ? t('웹 검색: 검색어만 보냄 (strict-local)')
                    : t('웹 검색: 보내기 전에 묻기 (strict-local)')}
                </Badge>
              ) : (
                <Badge tone={webSearchMode === 'on' ? 'accent' : 'neutral'}>
                  <Globe size={11} />
                  {`${t('웹 검색')}: ${webSearchModeLabel}`}
                  <button
                    type="button"
                    onClick={() => setWebSearchMode('auto')}
                    aria-label={t('웹 검색 자동으로 되돌리기')}
                    title={t('웹 검색 자동으로 되돌리기')}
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
            {activeSkills.map((skill) => (
              <Badge key={skill.id} tone="accent">
                <Sparkles size={11} />
                {skill.name}
                <button
                  type="button"
                  onClick={() => {
                    activeRestoreToken.current = null
                    const next = activeSkills
                      .filter((candidate) => candidate.id !== skill.id)
                      .map((candidate) => candidate.id)
                    liveActivatedSkillIds.current = next
                    setActivatedSkillIds(next)
                  }}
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
                  <span className="text-warn" title={f.form.advice}>{t('양식으로 쓰려면 HWPX로')}</span>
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
              shown={formOutput ?? output ?? detectedOutput ?? (outputSurface === 'report' ? 'web' : 'deck')}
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
              title={t('입력 없이 빈 시트를 편집기에 엽니다')}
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

        {isMedia && (
          <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-2.5 py-2">
            {kind === 'image' ? <ImageOptions model={model} /> : <AvOptions />}
            <span
              className={cn(
                'ml-auto pr-1 text-xs',
                unsupportedVideo || (costAsk === estimate && estimate > 0) ? 'text-warn' : 'text-faint',
              )}
            >
              {unsupportedVideo
                ? t('이 모델은 이 조합을 만들지 않습니다')
                : costAsk === estimate && estimate > 0
                  ? t('예상 {n} 크레딧 · 한 번 더 보내면 만듭니다').replace('{n}', estimate.toLocaleString())
                  : kind === 'image' && FIGURE_STYLES[imageOptions.style] && !modelDrawsFigure(model)
                  // Shapes drawn by code from a text model's flowchart, not priced as a picture.
                  ? t('도식은 글 모델이 씁니다 · 이미지 요금이 아닙니다')
                  : kind === 'image' && FIGURE_STYLES[imageOptions.style]
                    ? t.n('선택한 이미지 모델이 그립니다 · 예상 {n} 크레딧', estimate)
                    : kind === 'av' && avOptions.mode === 'audio' && model && estimate === 0
                        && !tokenPricedAudio
                      ? t('무료')
                    : tokenPricedAudio
                      ? t('쓴 만큼 크레딧이 나갑니다')
                    : t.n('예상 {n} 크레딧', estimate)}
            </span>
          </div>
        )}

        {/* A phone is one line — 「+」, the text, send — that grows with the text. */}
        <div className={cn(phone && 'flex items-end gap-1 px-1.5 py-1.5')}>
          {phone && plusMenu}
          <textarea
            ref={ref}
            autoFocus={autoFocus}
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
                ? t('듣고 있습니다. 스페이스를 떼면 받아 적습니다')
                : recording && holding
                  ? t('떼면 받아 적습니다')
                : recording && micInSendSlot
                  ? t('다시 누르면 끝냅니다')
                : transcribing
                  ? t('받아쓰는 중…')
                  : editSource
                    ? t('어떻게 고칠지 적으세요. 예: 배경을 밤하늘로 바꿔 줘')
                  : pending
                    ? pending.stage === 'clarify'
                      ? t('답을 적거나, 위에서 고르세요')
                      : t('고칠 곳을 적어 주세요. 그대로 좋으면 위 버튼을 누르세요')
                    : session?.artifactId && (kind === 'report' || kind === 'slides')
                      // The document is made: the next message changes it.
                      ? kind === 'slides'
                        ? t('고칠 곳을 적으세요. 예: 3번 장을 표로 바꿔 줘')
                        : t('고칠 곳을 적으세요. 예: 2절을 더 짧게 써 줘')
                      : t(placeholders[kind])
            }
            aria-label={t('프롬프트 입력')}
            data-composer=""
            className={cn(
              'block resize-none overflow-y-hidden bg-transparent text-md leading-relaxed text-fg placeholder:text-faint focus:outline-none phone:text-[1rem] phone:leading-[1.6]',
              phone ? 'min-w-0 flex-1 self-center px-1.5 py-1' : 'w-full px-4 pt-3.5 pb-1',
            )}
          />
          {phone && micButton}
          {phone && (holdMicButton || sendButton)}
        </div>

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

        {!phone && (
          <div className="flex items-center gap-1 px-2 pb-2">
            {plusMenu}
            {micButton}
            {voiceButton}
            <div className="ml-auto flex min-w-0 items-center gap-1">
              {contextGauge}
              {reasoningChip}
              {/* A narrow column (a document open beside it): the model's name shortens inside the box. */}
              <span className="flex min-w-0 shrink [&>fieldset>div]:min-w-0 [&>fieldset>div]:max-w-full [&>fieldset>div]:shrink [&_button]:max-w-full" data-testid="composer-model-slot">{modelPicker}</span>
              {sendButton}
            </div>
          </div>
        )}
      </div>
      {/* The phone's line has no room for the model; it sits just under the box. */}
      {/* Wraps rather than overflowing: right-aligned content wider than the row ran past the left gutter. */}
      {phone && modelPicker && (
        <div className="mt-1 flex min-w-0 flex-wrap items-center justify-end gap-1" data-testid="composer-phone-row">
          {contextGauge}
          {reasoningChip}
          <span className="flex min-w-0 max-w-full [&>fieldset>div]:max-w-full [&>fieldset>div]:min-w-0 [&>fieldset>div]:shrink [&_button]:max-w-full">{modelPicker}</span>
        </div>
      )}
      {strictHint && (
        <p
          id={strictHintId}
          data-testid="strict-start-hint"
          className="mt-1 flex items-center justify-end gap-1 px-1 text-right text-xs text-faint"
        >
          <ShieldCheck size={12} className="shrink-0" aria-hidden />
          <span>{strictHint}</span>
        </p>
      )}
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
          {t('앞 질문을 보내는 중입니다.')}
        </p>
      )}
      {queuedSend && (
        <p role="status" className="mt-2 flex items-center gap-2 px-1 text-sm text-muted">
          <Loader2 size={13} className="shrink-0 animate-spin" />
          <span className="min-w-0 flex-1">
            {uploading
              ? t('첨부를 다 올리면 바로 보냅니다')
              : adding !== null
                ? t('스킬을 추가하면 바로 보냅니다')
                : t('모델을 불러오면 바로 보냅니다')}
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
        {busy && isMedia
            ? t('생성 중입니다 — 완료되면 위 카드가 결과로 바뀝니다')
            : kind === 'image'
              ? t('Enter로 생성 · 만든 이미지는 파일함에 쌓입니다')
              : kind === 'av' && avOptions.mode === 'audio'
                ? t('Enter로 생성 · 음성과 음악은 파일함에 쌓입니다')
                : kind === 'av'
                  ? t('Enter로 생성 · 동영상은 몇 분 걸리고 진행은 카드에 표시됩니다')
                  : kind === 'slides' && outputSurface && (output ?? detectedOutput) === 'pptx'
                    ? t('Enter로 생성 · PowerPoint 편집기가 열리고 대화가 그 파일을 채웁니다')
                    : kind === 'slides'
                    ? t('Enter로 생성 · 구성을 잡은 뒤 한 장씩 채웁니다')
                    : `${t('Enter 전송, Shift+Enter 줄바꿈')}, ${isMac() ? 'Cmd' : 'Ctrl'}+/ ${t('단축키 보기')}`}
      </p>

      <Modal
        open={pendingPrivacy !== null}
        onClose={dismissPrivacyDecision}
        title={t('개인정보가 포함된 요청입니다')}
        description={t('외부 모델로 보내기 전에 처리 방법을 선택하세요. 탐지된 실제 값은 표시하거나 기록하지 않습니다.')}
        width="max-w-xl"
        footer={
          <Button
            disabled={privacyRetrying}
            onClick={dismissPrivacyDecision}
          >
            {t('편집으로 돌아가기')}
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
            <div className="flex flex-wrap gap-1.5" aria-label={t('탐지된 개인정보 범주')}>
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
                  <span className="text-muted">{t('전환할 로컬 모델')}</span>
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
                  {t('안전한 로컬 모델로 전환')}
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
                {t('가린 뒤 기존 모델 사용')}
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
                  {t('원문을 외부 모델로 전송')}
                </Button>
              )}
            </div>
            {pendingPrivacy.webSearch &&
              pendingPrivacy.decision.allowedActions.includes('route_strict_local') && (
                <p className="text-sm text-warn">
                  {t('안전한 로컬 모델은 외부에 연결하지 않습니다. 그 버튼을 고르면 이 요청은 웹 검색 없이 실행됩니다.')}
                </p>
              )}
            {pendingPrivacy.decision.safeModels.length === 0 && (
              <p className="text-sm text-warn">
                {t('관리자가 설정한 strict-local 모델이 없어 마스킹하거나 내용을 편집해야 합니다.')}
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
