import { previewSentence } from '@/lib/previewText'
import { ListPager } from '@/components/ui/ListPager'
import { pageOf, usePaging } from '@/lib/usePaging'
import { ArrowLeft, Brain, CircleAlert, ExternalLink, FileText, Link2, Loader2, MoreHorizontal, Pencil, Plus, RefreshCw, Sparkles, Trash2, Upload, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { PageBody } from '@/components/layout/AppShell'
import { TopBar } from '@/components/layout/TopBar'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  Dropdown,
  EmptyState,
  Field,
  Input,
  MenuItem,
  MenuLabel,
  MenuSeparator,
  Modal,
  Tabs,
  Textarea,
  useMenuClose,
} from '@/components/ui'
import { ApiError, downloadFile, errorMessage } from '@/lib/api'
import { currentLang } from '@/lib/i18n'
import { PROJECT_EMOJIS, isMediaKind, kindMeta, kindOrder } from '@/lib/kinds'
import { memoryTypeLabel } from '@/lib/memoryTypes'
import { cn, formatTokens } from '@/lib/utils'
import { MediaDialog } from '@/components/files/MediaPlayer'
import { mediaPreflight } from '@/lib/media'
import { isReading, ocrNote, useOcrProgress } from '@/lib/ocr'
import {
  MemoryEditor,
  emptyMemory,
  memoryTypeTone,
} from '@/components/memory/MemoryEditor'
import { useFileDrop } from '@/lib/useFileDrop'
import { useStore } from '@/store/useStore'
import { startFailure, uploadFailure } from '@/lib/failures'
import type { MemoryEntry, Session } from '@/types'
import { useMarkUnsaved } from '@/lib/unsaved'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { useT } from '@/lib/useT'
import { ProjectSearchConsent } from '@/components/projects/ProjectSearchConsent'
import { ProjectFormFiles } from '@/components/projects/ProjectFormFiles'
import { isListed } from '@/lib/listed'
import { KNOWLEDGE_ACCEPT, knowledgeKinds, knowledgeRefusal } from '@/lib/knowledgeFiles'
import { RelTime } from '@/components/ui/RelTime'
import { ProjectDesignBrief } from '@/components/projects/ProjectDesignBrief'
import { SHELF_NAMES, withNames } from '@/lib/shelfNames'
import { BringSession } from '@/components/projects/BringSession'
import { SavedText } from '@/components/projects/SavedText'
import { AddTextModal } from '@/components/shelf/AddTextModal'
import { NotesTab } from '@/components/shelf/NotesTab'
import { SourceGuide } from '@/components/shelf/SourceGuide'
import { StudioTab } from '@/components/shelf/StudioTab'
import type { Translator } from '@/lib/useT'

type Tab = 'sessions' | 'knowledge' | 'studio' | 'skills' | 'memory'

/** Closes the menu on pick. */
function EmojiGrid({ onPick }: { onPick: (emoji: string) => void }) {
  const close = useMenuClose()
  return (
    <div className="grid grid-cols-4 gap-1 p-1">
      {PROJECT_EMOJIS.map((e) => (
        <button
          key={e}
          onClick={() => {
            onPick(e)
            close()
          }}
          className="grid size-9 place-items-center rounded-control text-lg transition-colors hover:bg-elevated"
        >
          {e}
        </button>
      ))}
    </div>
  )
}

/** Mirrors server delete: knowledge files, notes and studio items go; sessions detached, artifacts stay. */
const DELETE_SCOPE =
  '되돌릴 수 없습니다. 지침, 지식 파일, 노트, 스튜디오 항목이 삭제됩니다. 대화와 아티팩트는 삭제되지 않습니다.'

export function ProjectDetailPage() {
  const t = useT()
  const phone = useMediaQuery('(max-width: 40rem)')
  const { projectId } = useParams()
  const navigate = useNavigate()
  const {
    projects,
    sessions,
    skills,
    enabledKinds,
    memories,
    updateProject,
    deleteProject,
    newSession,
    setNotice,
    loadWorkspace,
    uploadFile,
    addProjectUrl,
    deleteFile,
    moveSessionToProject,
    deleteMemory,
    refreshProjectFile,
    reindexProject,
    addProjectFile,
    setDraft,
  } = useStore()
  const project = projects.find((p) => p.id === projectId)
  // Scanned files read in the background; rows follow the pages.
  useOcrProgress(project?.files ?? [], refreshProjectFile)
  const [tab, setTab] = useState<Tab>('sessions')
  const [shelf, setShelf] = useState<'sources' | 'notes'>('sources')
  const [instructions, setInstructions] = useState(project?.instructions ?? '')
  const [dirty, setDirty] = useState(false)
  const [savingInstructions, setSavingInstructions] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [editing, setEditing] = useState<{
    name: string
    emoji: string
    description: string
  } | null>(null)
  const [memoryDraft, setMemoryDraft] = useState<MemoryEntry | null>(null)
  const [uploading, setUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState<{ name: string; sent: number; total: number } | null>(null)
  const [mediaNotes, setMediaNotes] = useState<string[]>([])
  /** The video file open in the player. */
  const [playing, setPlaying] = useState<{ id: string; name: string } | null>(null)
  const [fileError, setFileError] = useState<string | null>(null)
  const [urlOpen, setUrlOpen] = useState(false)
  const [urlError, setUrlError] = useState<string | null>(null)
  const urlInputRef = useRef<HTMLInputElement>(null)
  const [urlDraft, setUrlDraft] = useState('')
  const [urlBusy, setUrlBusy] = useState(false)
  const [expandedFile, setExpandedFile] = useState<string | null>(null)
  // 지식 서가: a file's guide open, the project's guide open, pasted text.
  const [guideFile, setGuideFile] = useState<string | null>(null)
  const [projectGuide, setProjectGuide] = useState(false)
  const [pasting, setPasting] = useState(false)
  // 색인하기: documents the meaning search does not cover yet.
  const [reindexing, setReindexing] = useState(false)
  const [reindexNote, setReindexNote] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  // Hook above the early return; uploader defined after.
  const addKnowledgeRef = useRef<(files: File[]) => void>(() => {})
  const knowledgeDrop = useFileDrop(
    (files) => addKnowledgeRef.current(files),
    tab === 'knowledge',
  )

  useEffect(() => {
    void loadWorkspace()
  }, [loadWorkspace])

  // The sidebar holds only the recent conversations; the project's older ones come with it.
  const loadProjectSessions = useStore((s) => s.loadProjectSessions)
  useEffect(() => {
    if (projectId) void loadProjectSessions(projectId).catch(() => {})
  }, [projectId, loadProjectSessions])

  // Instructions typed and not saved: leaving asks first.
  useMarkUnsaved(`project.instructions.${projectId}`, dirty)

  // Fill once loaded, unless already edited.
  useEffect(() => {
    if (project && !dirty) setInstructions(project.instructions)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project?.id, project?.instructions])

  // Pages of the long tabs; hooks stay above the early return.
  const sessionsPaging = usePaging(
    project ? sessions.filter((c) => c.projectId === project.id && !c.unsent).length : 0,
    [projectId],
  )
  const filesPaging = usePaging(project?.files.length ?? 0, [projectId])
  const memoriesPaging = usePaging(project ? memories.filter((m) => m.scope === project.id).length : 0, [projectId])

  if (!project) {
    return (
      <>
        <TopBar />
        <PageBody>
          <EmptyState icon={<FileText size={18} />} title={t('프로젝트를 찾을 수 없습니다')} />
        </PageBody>
      </>
    )
  }

  const projectSessions = sessions.filter((c) => c.projectId === project.id && !c.unsent)
  const projectSkills = skills.filter((s) => project.skillIds.includes(s.id))
  const validProjectSkillIds = project.skillIds.filter((id) =>
    skills.some((skill) => skill.id === id && skill.enabled),
  )
  const projectMemories = memories.filter((m) => m.scope === project.id)
  // Document-shaped templates only.
  const english = currentLang() === 'en'
  const totalTokens = project.files.reduce((sum, f) => sum + f.tokens, 0)

  const unindexed = project.files.some((f) => f.indexed === false && !f.error && !isReading(f))
  const reindex = async () => {
    setReindexing(true)
    setReindexNote(null)
    setFileError(null)
    try {
      const { attempted, indexed } = await reindexProject(project.id)
      setReindexNote(
        t('문서 {attempted}개 중 {indexed}개를 색인했습니다.')
          .replace('{indexed}', String(indexed))
          .replace('{attempted}', String(attempted)),
      )
    } catch (err) {
      setFileError(
        err instanceof ApiError && err.detail === 'index_unavailable'
          ? t('검색 색인 서비스에 연결하지 못했습니다. 잠시 뒤 다시 시도하세요.')
          : errorMessage(err, t('색인하지 못했습니다. 잠시 뒤 다시 시도하세요.')),
      )
    } finally {
      setReindexing(false)
    }
  }

  const addKnowledgeFiles = async (picked: File[]) => {
    if (!picked.length) return
    const problems: string[] = []
    const readable = picked.filter((file) => {
      const refusal = knowledgeRefusal(file, t)
      if (refusal) problems.push(refusal)
      return !refusal
    })
    setFileError(problems.length ? problems.join(' ') : null)
    if (!readable.length) return
    setUploading(true)
    const notes: string[] = []
    try {
      for (const file of readable) {
        // a long video says what reading it takes before it goes up; one that cannot be read stays
        const { note, refusal } = await mediaPreflight(file, t).catch(() => ({ note: null, refusal: null }))
        if (refusal) {
          problems.push(`${file.name}: ${refusal}`)
          continue
        }
        if (note) notes.push(note)
        setMediaNotes([...notes])
        await uploadFile(file, {
          projectId: project.id,
          onProgress: (sent, total) => setUploadProgress({ name: file.name, sent, total }),
        }).catch((err) => {
          problems.push(`${file.name}: ${uploadFailure(err, t)}`)
        })
        setUploadProgress(null)
      }
    } finally {
      setUploading(false)
      setUploadProgress(null)
      setMediaNotes([])
      setFileError(problems.length ? problems.join(' ') : null)
    }
  }
  addKnowledgeRef.current = addKnowledgeFiles

  const openFile = async (id: string, name: string) => {
    setFileError(null)
    try {
      await downloadFile(id, name)
    } catch (err) {
      setFileError(errorMessage(err, t('파일을 내려받지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    }
  }

  /** A suggested question: a new conversation in the project with it in the composer. */
  const ask = (question: string) =>
    void newSession('chat', { projectId: project.id })
      .then((id) => {
        navigate(`/s/${id}`)
        setDraft(question)
      })
      .catch((err: unknown) => setNotice(startFailure(err, t)))

  const saveUrl = async () => {
    if (urlBusy) return
    const url = urlDraft.trim()
    if (!/^https?:\/\/\S+/i.test(url)) {
      setUrlError(
        url
          ? t('http:// 또는 https://로 시작하는 주소를 입력하세요.')
          : t('웹페이지 주소를 입력하세요.'),
      )
      urlInputRef.current?.focus()
      return
    }
    setUrlBusy(true)
    setUrlError(null)
    try {
      await addProjectUrl(project.id, url)
      setUrlDraft('')
      setUrlOpen(false)
    } catch (err) {
      setUrlError(urlFailure(err, t))
      // Back to the address, selected, for in-place correction.
      urlInputRef.current?.focus()
      urlInputRef.current?.select()
    } finally {
      setUrlBusy(false)
    }
  }

  return (
    <>
      <TopBar
        left={
          <button
            onClick={() => navigate('/projects')}
            className="flex items-center gap-1.5 text-base text-muted hover:text-fg"
          >
            <ArrowLeft size={14} />
            {t('프로젝트')}
          </button>
        }
      />
      <Modal
        open={urlOpen}
        onClose={() => {
          if (urlBusy) return
          setUrlOpen(false)
          setUrlError(null)
        }}
        title={t('웹 자료 추가')}
        description={t('페이지의 현재 내용을 저장합니다. 이후 원문이 변경되어도 반영되지 않습니다.')}
        footer={
          <>
            <Button onClick={() => setUrlOpen(false)} disabled={urlBusy}>{t('취소')}</Button>
            <Button variant="primary" onClick={() => void saveUrl()} aria-busy={urlBusy || undefined}>
              {urlBusy && <Loader2 size={14} className="animate-spin" aria-hidden />}
              {urlBusy ? t('읽는 중…') : t('내용 저장')}
            </Button>
          </>
        }
      >
        <form
          noValidate
          onSubmit={(event) => {
            event.preventDefault()
            void saveUrl()
          }}
        >
          <Field label={t('웹페이지 주소')} required error={urlError}>
            <Input
              ref={urlInputRef}
              type="url"
              inputMode="url"
              value={urlDraft}
              onChange={(event) => {
                setUrlDraft(event.target.value)
                setUrlError(null)
              }}
              placeholder="https://example.com/report"
              autoFocus
            />
          </Field>
        </form>
      </Modal>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
        <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
          <div className="flex min-w-0 items-start gap-3">
            <Dropdown
              trigger={() => (
                <button
                  aria-label={t('아이콘 변경')}
                  title={t('아이콘 변경')}
                  className="grid size-11 shrink-0 place-items-center rounded-card border border-line bg-elevated text-xl transition-colors hover:border-line-strong hover:bg-panel"
                >
                  {project.emoji}
                </button>
              )}
            >
              <EmojiGrid onPick={(emoji) => void updateProject(project.id, { emoji })} />
            </Dropdown>
            <div className="min-w-0 pt-1">
              <h1 className="truncate text-2xl font-semibold tracking-tight">{project.name}</h1>
              {project.description && (
                <p className="mt-1 text-base text-muted">{project.description}</p>
              )}
            </div>
          </div>
          <div className="flex shrink-0 gap-2">
            <Dropdown
              align="right"
              trigger={() => (
                <Button variant="primary" size="sm">
                  <Plus size={14} />
                  {t('새로 시작')}
                </Button>
              )}
            >
              <MenuLabel>{t('무엇을 만들까요?')}</MenuLabel>
              {kindOrder
                .filter((k) => enabledKinds.includes(k) && !isMediaKind(k))
                .map((k) => {
                  const meta = kindMeta[k]
                  const KindIcon = meta.icon
                  return (
                    <MenuItem
                      key={k}
                      icon={<KindIcon size={14} style={{ color: meta.color }} />}
                      onClick={() =>
                        void newSession(k, { projectId: project.id })
                          .then((id) => navigate(`/s/${id}`))
                          .catch((err: unknown) => setNotice(startFailure(err, t)))
                      }
                    >
                      {t(meta.label)}
                    </MenuItem>
                  )
                })}
            </Dropdown>
            <Dropdown
              align="right"
              trigger={() => (
                <Button variant="ghost" size="icon" aria-label={t('더 보기')}>
                  <MoreHorizontal size={16} />
                </Button>
              )}
            >
              <MenuItem
                icon={<Pencil size={14} />}
                onClick={() =>
                  setEditing({
                    name: project.name,
                    emoji: project.emoji,
                    description: project.description,
                  })
                }
              >
                {t('이름 · 설명')}
              </MenuItem>
              <MenuSeparator />
              <MenuItem danger icon={<Trash2 size={14} />} onClick={() => setConfirmDelete(true)}>
                {t('프로젝트 삭제')}
              </MenuItem>
            </Dropdown>
          </div>
        </div>

        <Modal
          open={!!editing}
          onClose={() => setEditing(null)}
          title={t('프로젝트 정보')}
          footer={
            <>
              <Button onClick={() => setEditing(null)}>{t('취소')}</Button>
              <Button
                variant="primary"
                disabled={!editing?.name.trim()}
                onClick={() => {
                  if (editing) updateProject(project.id, editing)
                  setEditing(null)
                }}
              >
                {t('저장')}
              </Button>
            </>
          }
        >
          {editing && (
            <>
              <Field label={t('이름')}>
                <Input
                  value={editing.name}
                  onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                />
              </Field>
              <Field label={t('설명')}>
                <Input
                  value={editing.description}
                  onChange={(e) => setEditing({ ...editing, description: e.target.value })}
                />
              </Field>
            </>
          )}
        </Modal>

        <div className="grid gap-6 lg:grid-cols-[1fr_320px] lg:items-start">
        <aside className="order-2 space-y-4 lg:sticky lg:top-6">
        <Card className="p-4">
          <div className="mb-2 flex items-center justify-between">
            <div>
              <p className="text-base font-medium">{t('프로젝트 지침')}</p>
              <p className="text-sm text-muted">
                {t('이 프로젝트의 모든 대화에 적용됩니다.')}
              </p>
            </div>
            {dirty && (
              <Button
                variant="primary"
                size="sm"
                disabled={savingInstructions}
                onClick={async () => {
                  // Unsaved until the server has it: a refusal leaves the text and 저장 in place.
                  setSavingInstructions(true)
                  const saved = await updateProject(project.id, { instructions })
                  setSavingInstructions(false)
                  if (saved) setDirty(false)
                }}
              >
                {savingInstructions ? t('저장 중…') : t('저장')}
              </Button>
            )}
          </div>
          <Textarea
            rows={5}
            value={instructions}
            aria-label={t('프로젝트 지침')}
            readOnly={savingInstructions}
            onChange={(e) => {
              setInstructions(e.target.value)
              setDirty(true)
            }}
          />
        </Card>

        <ProjectFormFiles project={project} />

        <ProjectDesignBrief project={project} />

        <ProjectSearchConsent project={project} />

        </aside>

        <div className="order-1 min-w-0">
        <Tabs<Tab>
          value={tab}
          onChange={setTab}
          tabs={[
            { id: 'sessions', label: t('작업'), count: projectSessions.length },
            { id: 'knowledge', label: t('지식'), count: project.files.length },
            { id: 'studio', label: t(SHELF_NAMES.studio) },
            { id: 'memory', label: t('메모리'), count: projectMemories.length },
            { id: 'skills', label: t('스킬'), count: projectSkills.length },
          ]}
        />

        <div className="pt-4">
          {tab === 'sessions' && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-dashed border-line-strong px-4 py-3">
                <div className="min-w-[min(100%,16rem)] flex-1">
                  <p className="text-base font-medium">{t('기존 대화 가져오기')}</p>
                </div>
                <BringSession projectId={project.id} />
              </div>
              {projectSessions.length === 0 ? (
                <div className="flex justify-center py-12">
                  <Button
                    variant="primary"
                    onClick={() =>
                      void newSession('chat', { projectId: project.id })
                        .then((id) => navigate(`/s/${id}`))
                        .catch((err: unknown) => setNotice(startFailure(err, t)))
                    }
                  >
                    <Plus size={16} />
                    {t('새 대화')}
                  </Button>
                </div>
              ) : (
                <div className="space-y-2">
                {pageOf(projectSessions, sessionsPaging).map((c) => {
                  const meta = kindMeta[c.kind]
                  const KindIcon = meta.icon
                  return (
                    <Card
                      key={c.id}
                      onClick={() => navigate(`/s/${c.id}`)}
                      className="cursor-pointer px-4 py-3 transition-colors hover:bg-elevated"
                    >
                      <div className="flex items-center gap-3">
                        <KindIcon size={15} className="shrink-0" style={{ color: meta.color }} />
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-base font-medium">{c.title}</p>
                          <p className="mt-0.5 truncate text-sm text-muted" data-testid="project-session-line">
                            {/* A phone has no room for the time beside the row: it leads this line. */}
                            <span className="text-faint sm:hidden">
                              <RelTime iso={c.updatedAt} /> ·{' '}
                            </span>
                            {sessionLine(c, t)}
                          </p>
                        </div>
                        <span className="shrink-0 text-xs text-faint max-sm:hidden">
                          <RelTime iso={c.updatedAt} />
                        </span>
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label={t('{name}: 프로젝트에서 제거').replace('{name}', c.title)}
                          title={t('프로젝트에서 제거')}
                          onClick={(e) => {
                            e.stopPropagation()
                            void moveSessionToProject(c.id, null)
                          }}
                        >
                          <X size={13} />
                        </Button>
                      </div>
                    </Card>
                  )
                })}
                <ListPager paging={sessionsPaging} total={projectSessions.length} label={t('작업 페이지')} />
                </div>
              )}
            </div>
          )}

          {tab === 'knowledge' && (
            // The two halves of a project's knowledge: files it cites, and what the person keeps.
            <div className="mb-3 inline-flex gap-0.5 rounded-control bg-elevated p-0.5" role="group" aria-label={t('지식 보기')}>
              {([['sources', SHELF_NAMES.sources], ['notes', SHELF_NAMES.notes]] as const).map(([id, name]) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={shelf === id}
                  onClick={() => setShelf(id)}
                  className={cn(
                    'h-8 rounded-control px-3 text-sm transition-colors',
                    shelf === id ? 'bg-panel font-medium text-fg shadow-sm' : 'text-muted hover:text-fg',
                  )}
                >
                  {t(name)}
                </button>
              ))}
            </div>
          )}
          {tab === 'knowledge' && shelf === 'sources' && (
            <div className="relative space-y-3" {...knowledgeDrop.handlers}>
              {knowledgeDrop.over && (
                <div className="pointer-events-none absolute inset-0 z-10 grid place-items-center rounded-card border-2 border-dashed border-accent bg-accent-soft/90 text-base font-medium text-accent">
                  {t('여기에 놓으면 참고 파일로 추가됩니다')}
                </div>
              )}
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-dashed border-line-strong px-4 py-3">
                <div className="min-w-[min(100%,12rem)] flex-1">
                  <p className="text-base font-medium">{t('참고 파일')}</p>
                  <p className="text-sm text-muted">
                    {t('총 {n} 토큰 · 한 번에 처리할 수 있는 양의 약 {pct}%')
                      .replace('{n}', formatTokens(totalTokens))
                      .replace('{pct}', String(Math.round((totalTokens / 200_000) * 100)))}
                  </p>
                </div>
                <input
                  ref={fileInput}
                  type="file"
                  multiple
                  accept={KNOWLEDGE_ACCEPT}
                  className="hidden"
                  aria-label={t('참고 파일 선택')}
                  onChange={(e) => {
                    const picked = Array.from(e.target.files ?? [])
                    e.target.value = ''
                    void addKnowledgeFiles(picked)
                  }}
                />
                <div className="flex flex-wrap justify-end gap-2 max-sm:w-full max-sm:gap-1.5 max-sm:[&>button]:flex-1 max-sm:[&>button]:px-1.5">
                  <Button size="sm" onClick={() => setPasting(true)}>
                    <Plus size={14} />
                    {t('텍스트')}
                  </Button>
                  <Button size="sm" onClick={() => setUrlOpen(true)}>
                    <Link2 size={14} />
                    {t('웹 자료')}
                  </Button>
                  <Button size="sm" disabled={uploading} onClick={() => fileInput.current?.click()}>
                    <Upload size={14} className={uploading ? 'animate-pulse' : undefined} />
                    {uploading ? t('올리는 중') : t('파일 추가')}
                  </Button>
                </div>
              </div>
              {uploading && uploadProgress && uploadProgress.total > 0 && (
                <div data-testid="upload-progress" className="space-y-1 text-xs text-faint">
                  <p>
                    {t('{name} 올리는 중 {percent}%')
                      .replace('{name}', uploadProgress.name)
                      .replace('{percent}', String(Math.floor((uploadProgress.sent / uploadProgress.total) * 100)))}
                  </p>
                  <div className="h-1 overflow-hidden rounded bg-elevated">
                    <div className="h-full bg-accent" style={{ width: `${(uploadProgress.sent / uploadProgress.total) * 100}%` }} />
                  </div>
                </div>
              )}
              {uploading && mediaNotes.map((note) => (
                <p key={note} role="status" data-testid="media-estimate" className="text-xs text-muted">{note}</p>
              ))}
              {project.files.length > 0 && (
                <Card className="px-4 py-3" data-testid="project-guide">
                  <button
                    type="button"
                    aria-expanded={projectGuide}
                    onClick={() => setProjectGuide((v) => !v)}
                    className="flex w-full items-center gap-2 text-left"
                  >
                    <Sparkles size={15} className="shrink-0 text-accent" />
                    <span className="min-w-0 flex-1">
                      <span className="block text-base font-medium">{withNames(t('프로젝트 전체 {guide}'), t)}</span>
                      <span className="block text-sm text-muted">{t('자료 요약과 질문 예시를 보여 줍니다.')}</span>
                    </span>
                  </button>
                  {projectGuide && (
                    <div className="mt-3 border-t border-line pt-3">
                      <SourceGuide projectId={project.id} subject="project" onAsk={ask} />
                    </div>
                  )}
                </Card>
              )}
              {project.files.length === 0 ? (
                <EmptyState
                  icon={<FileText size={18} />}
                  title={t('참고 파일이 없습니다')}
                  description={t('{kinds} 파일을 올리면 이 프로젝트의 모든 대화에서 참고합니다.').replace(
                    '{kinds}',
                    knowledgeKinds(english ? 'en' : 'ko'),
                  )}
                />
              ) : (
                <>
                {pageOf(project.files, filesPaging).map((f) => (
                  <Card key={f.id} className="px-4 py-2.5" data-knowledge={f.id}>
                    {/* On a phone the name keeps the first line; the actions wrap under it. */}
                    <div className="flex items-center gap-x-3 gap-y-1 max-sm:flex-wrap">
                    {f.sourceUrl ? <Link2 size={15} className="shrink-0 text-accent" /> : <FileText size={15} className="shrink-0 text-faint" />}
                    <span className="min-w-0 flex-1 max-sm:basis-[calc(100%-15px-0.75rem)]" data-testid="knowledge-name">
                      <button
                        onClick={() => f.sourceUrl
                          ? window.open(f.sourceUrl, '_blank', 'noopener,noreferrer')
                          : f.mediaState ? setPlaying(f) : void openFile(f.id, f.name)}
                        title={f.mediaState ? t('동영상 열기') : t('원본 파일 내려받기')}
                        className="block max-w-full truncate text-left text-base text-accent hover:underline"
                      >
                        {f.name}
                      </button>
                      <span className="block text-xs text-faint">
                        {f.sourceUrl ? t('웹페이지 저장본') : f.size} · {t('{n} 토큰').replace('{n}', formatTokens(f.tokens))} · <RelTime iso={f.addedAt} />
                      </span>
                      {f.error && (
                        <span className="block text-xs text-warn">
                          {t('내용을 읽지 못함: {error}').replace('{error}', f.error)}
                        </span>
                      )}
                      {(() => {
                        const reading = ocrNote(f, t)
                        return reading ? (
                          <span
                            data-ocr={f.ocrState ?? undefined}
                            data-media={f.mediaState ?? undefined}
                            className={cn(
                              'flex items-center gap-1 text-xs',
                              reading.tone === 'warn' ? 'text-warn' : 'text-faint',
                            )}
                          >
                            {reading.tone === 'busy' && <Loader2 size={11} className="animate-spin" />}
                            {reading.text}
                          </span>
                        ) : null
                      })()}
                    </span>
                    <span className="flex shrink-0 items-center gap-1 max-sm:w-full max-sm:flex-wrap max-sm:justify-end max-sm:gap-0 max-sm:[&_button]:px-1.5" data-testid="knowledge-actions">
                    {/* Un-indexed rows: word search only. */}
                    {f.indexed === false && !f.error && !isReading(f) && (
                      <span
                        title={t('단어 검색은 가능하지만 의미 기반 검색에는 아직 포함되지 않았습니다')}
                        className="flex shrink-0 items-center gap-1 text-xs text-faint"
                      >
                        <CircleAlert size={11} />
                        {t('색인되지 않음')}
                      </span>
                    )}
                    {!f.error && f.tokens > 0 && (
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-expanded={guideFile === f.id}
                        onClick={() => setGuideFile((id) => (id === f.id ? null : f.id))}
                      >
                        {t(SHELF_NAMES.guide)}
                      </Button>
                    )}
                    {f.preview && (
                      <Button variant="ghost" size="sm" onClick={() => setExpandedFile((id) => id === f.id ? null : f.id)}>
                        {expandedFile === f.id ? t('미리보기 닫기') : phone ? t('내용 보기') : t('저장된 내용 보기')}
                      </Button>
                    )}
                    {f.sourceUrl && <a href={f.sourceUrl} target="_blank" rel="noreferrer" aria-label={t('{name} 원문 열기').replace('{name}', f.name)} className="text-faint hover:text-accent"><ExternalLink size={14} /></a>}
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('{name} 삭제').replace('{name}', f.name)}
                      onClick={() => void deleteFile(f.id)}
                    >
                      <Trash2 size={14} />
                    </Button>
                    </span>
                    </div>
                    {guideFile === f.id && (
                      <div className="mt-2 border-t border-line pt-2">
                        <SourceGuide projectId={project.id} subject={f.id} onAsk={ask} />
                      </div>
                    )}
                    {expandedFile === f.id && f.preview && (
                      <div className="mt-2 rounded-control border border-line bg-elevated px-3 py-2 text-sm leading-relaxed text-muted" data-testid="knowledge-preview">
                        <SavedText fileId={f.id} preview={f.preview} />
                      </div>
                    )}
                  </Card>
                ))}
                <ListPager paging={filesPaging} total={project.files.length} label={t('참고 파일 페이지')} />
                </>
              )}
              {(unindexed || reindexing) && (
                <div className="flex justify-end">
                  <Button size="sm" disabled={reindexing} onClick={() => void reindex()}>
                    {reindexing ? (
                      <Loader2 size={13} className="animate-spin" />
                    ) : (
                      <RefreshCw size={13} />
                    )}
                    {t('색인하기')}
                  </Button>
                </div>
              )}
              {reindexNote && (
                <p role="status" className="text-base text-muted">
                  {reindexNote}
                </p>
              )}
              {fileError && <p role="alert" className="text-base text-danger">{fileError}</p>}
            </div>
          )}

          {tab === 'studio' && <StudioTab projectId={project.id} />}

          {tab === 'knowledge' && shelf === 'notes' && <NotesTab projectId={project.id} />}

          {tab === 'skills' && (
            <div className="space-y-2">
              {projectSkills.map((s) => (
                <Card key={s.id} className="flex items-start gap-3 px-4 py-3">
                  <Sparkles size={15} className="mt-0.5 shrink-0 text-accent" />
                  <div className="min-w-0 flex-1">
                    <p className="text-base font-medium">{s.name}</p>
                    <p className="text-sm text-muted">{s.description}</p>
                  </div>
                  <Badge tone={s.enabled ? 'success' : 'neutral'}>
                    {s.enabled ? t('사용 중') : t('사용 중지')}
                  </Badge>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={t('{name} 제거').replace('{name}', s.name)}
                    onClick={() =>
                      void updateProject(project.id, {
                        skillIds: validProjectSkillIds.filter((id) => id !== s.id),
                      })
                    }
                  >
                    <X size={13} />
                  </Button>
                </Card>
              ))}
              <Dropdown
                className="min-w-72"
                trigger={() => (
                  <Button size="sm">
                    <Plus size={14} />
                    {t('스킬 선택')}
                  </Button>
                )}
              >
                <MenuLabel>{t('입력창에 먼저 표시할 스킬')}</MenuLabel>
                {skills
                  .filter((skill) => skill.enabled && (isListed(skill) || validProjectSkillIds.includes(skill.id)))
                  .map((skill) => {
                    const selected = validProjectSkillIds.includes(skill.id)
                    return (
                      <MenuItem
                        key={skill.id}
                        checked={selected}
                        onClick={() =>
                          void updateProject(project.id, {
                            skillIds: selected
                              ? validProjectSkillIds.filter((id) => id !== skill.id)
                              : [...validProjectSkillIds, skill.id],
                          })
                        }
                      >
                        {skill.name}
                      </MenuItem>
                    )
                  })}
              </Dropdown>
            </div>
          )}

          {tab === 'memory' && (
            <div className="space-y-3">
              {/* Agents' `share_note` writes here too. */}
              <div className="flex items-center justify-between rounded-card border border-dashed border-line-strong px-4 py-3">
                <div>
                  <p className="text-base font-medium">{t('프로젝트 메모리')}</p>
                  <p className="text-sm text-muted">{t('AI가 모든 대화에서 참고합니다.')}</p>
                </div>
                <Button size="sm" onClick={() => setMemoryDraft(emptyMemory(project.id))}>
                  <Plus size={14} />
                  {t('메모리 추가')}
                </Button>
              </div>
              {projectMemories.length === 0 ? (
                <EmptyState
                  icon={<Brain size={18} />}
                  title={t('이 프로젝트에 저장된 메모리가 없습니다')}
                  description={t('대화에서 확인된 사실이 여기에 저장되고, 이후 대화에서 근거로 사용됩니다.')}
                />
              ) : (
                <div className="space-y-2">
                  {pageOf(projectMemories, memoriesPaging).map((m) => (
                    <Card key={m.id} className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <span className="min-w-0 truncate font-mono text-sm text-accent">
                          {m.name}
                        </span>
                        <Badge tone={memoryTypeTone[m.type]}>{t(memoryTypeLabel[m.type])}</Badge>
                        <span className="ml-auto flex shrink-0 items-center gap-0.5">
                          <Button
                            variant="ghost"
                            size="icon"
                            aria-label={t('{name} 편집').replace('{name}', m.name)}
                            onClick={() => setMemoryDraft(m)}
                          >
                            <Pencil size={13} />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            aria-label={t('{name} 삭제').replace('{name}', m.name)}
                            onClick={() => void deleteMemory(m.id)}
                          >
                            <Trash2 size={13} />
                          </Button>
                        </span>
                      </div>
                      <p className="mt-1 text-base text-muted">{m.description}</p>
                      {m.body && (
                        <p className="mt-1 line-clamp-3 text-sm whitespace-pre-wrap text-faint">
                          {m.body}
                        </p>
                      )}
                    </Card>
                  ))}
                  <ListPager paging={memoriesPaging} total={projectMemories.length} label={t('메모리 페이지')} />
                </div>
              )}
            </div>
          )}
        </div>
        </div>
        </div>
        </div>
      </div>

      <ConfirmDialog
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        onConfirm={() => {
          void deleteProject(project.id)
          navigate('/projects')
        }}
        title={t('{name} 삭제').replace('{name}', project.name)}
        description={t(DELETE_SCOPE)}
      />

      <AddTextModal
        projectId={project.id}
        open={pasting}
        onClose={() => setPasting(false)}
        onAdded={(row) => addProjectFile(project.id, row)}
      />

      <MemoryEditor
        draft={memoryDraft}
        onDraft={setMemoryDraft}
        onClose={() => setMemoryDraft(null)}
        lockScope
      />
      {playing && <MediaDialog fileId={playing.id} name={playing.name} onClose={() => setPlaying(null)} />}
    </>
  )
}

/** A project conversation's second line: its latest message, else what it made, else its kind. */
function sessionLine(session: Session, t: Translator): string {
  const said = previewSentence(session.preview)
  if (said) return said
  const made = session.made
  if (made) {
    const noun = { image: '이미지 {n}장', video: '동영상 {n}개', narration: '내레이션 {n}개', music: '음악 {n}곡' }[made.kind]
    return t(noun).replace('{n}', String(made.count))
  }
  if (session.messageCount > 0) return t.n('메시지 {n}개', session.messageCount)
  return t(kindMeta[session.kind].label)
}

function urlFailure(err: unknown, t: Translator): string {
  const detail = err instanceof ApiError ? err.detail : ''
  if (detail === '주소의 호스트를 찾을 수 없습니다.') {
    return t('이 주소에 연결할 수 없습니다. 주소를 확인하거나 페이지를 PDF로 저장해 올리세요.')
  }
  if (detail === '내부 네트워크 주소는 읽을 수 없습니다.') {
    return t('내부 네트워크 주소는 읽을 수 없습니다. 페이지를 PDF로 저장해 올리세요.')
  }
  if (detail === 'page_unreadable') {
    return t('이 페이지에서 텍스트를 찾지 못했습니다. 페이지를 PDF로 저장해 올리세요.')
  }
  if (detail === 'fetch_unavailable') {
    return t('웹페이지 읽기 기능이 꺼져 있습니다. 관리자에게 문의하거나 페이지를 PDF로 저장해 올리세요.')
  }
  return errorMessage(err, t('웹페이지를 불러오지 못했습니다. 주소를 확인하거나 페이지를 PDF로 저장해 올리세요.'))
}
