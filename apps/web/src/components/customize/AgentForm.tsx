import { ChevronRight, Globe, Lock } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { AgentKnowledge } from '@/components/agents/AgentKnowledge'
import { GapQuestionsEditor, InheritedQuestions } from '@/components/agents/GapQuestionsEditor'
import { gapFieldId, gapProblems, type GapProblem } from '@/lib/gapQuestions'
import { ProcessSection } from '@/components/agents/ProcessSection'
import { fullSettings, ProcessSettingsEditor } from '@/components/agents/ProcessSettingsEditor'
import { DOC_FORMATS, RETIRED_FORMATS } from '@/components/report/docFormats'
import { Button, Field, Input, ResourceStatus, Select, Textarea } from '@/components/ui'
import { agentSaveError, type AgentErrorPlace } from '@/lib/agentErrors'
import { agentsApi, errorCode, errorMessage, processApi } from '@/lib/api'
import { processOf, processPayload, useProcessCatalogue, type ProcessDraft } from '@/lib/process'
import { agentKinds, kindMeta, kindOrder, skillsOffSurface } from '@/lib/kinds'
import { NAME_LIMIT } from '@/lib/limits'
import { useTemplateCatalogue } from '@/lib/templates'
import { useMarkUnsaved } from '@/lib/unsaved'
import { useT } from '@/lib/useT'
import { cn } from '@/lib/utils'
import { useStore } from '@/store/useStore'
import type { Agent, SessionKind, Skill, WebSearchMode } from '@/types'
import { slugify } from './formModel'
import { FormFilesField } from '@/components/projects/ProjectFormFiles'
import { DesignBriefField } from '@/components/projects/ProjectDesignBrief'
import { AgentSkillList, OffSurfaceNote, StartSurfaceNote, ToolPicker } from './Pickers'

/** Draft with `kinds`, minus bindings those kinds don't offer. */
function withinKinds(draft: Agent, kinds: SessionKind[]): Agent {
  const next = { ...draft, kinds }
  const offered = agentKinds(next)
  return {
    ...next,
    surface: next.surface && offered.includes(next.surface) ? next.surface : null,
    docFormat: offered.includes('report') ? next.docFormat : null,
  }
}

/** Kept-on skills set; a new one usable only on another screen makes the agent open there. */
function withSkillSurface(draft: Agent, activeSkillIds: string[], skills: Skill[]): Agent {
  const next = { ...draft, activeSkillIds }
  if (draft.surface) return next
  const start = agentKinds(draft)[0] ?? 'chat'
  const added = activeSkillIds
    .filter((id) => !draft.activeSkillIds.includes(id))
    .map((id) => skills.find((s) => s.id === id))
    .find((s) => !!s && s.kinds.length > 0 && !s.kinds.includes(start))
  if (!added) return next
  const offered = agentKinds(draft)
  const kind = added.kinds.find((k) => offered.includes(k)) ?? added.kinds[0]
  const kinds = draft.kinds.length === 0 || draft.kinds.includes(kind) ? draft.kinds : [...draft.kinds, kind]
  return { ...withinKinds(next, kinds), surface: kind }
}

/** Folded settings group, closed by default. */
export function Group({
  title,
  hint,
  children,
  testId,
  open,
}: {
  title: string
  hint?: string
  children: ReactNode
  testId?: string
  open?: boolean
}) {
  return (
    <details className="group rounded-card border border-line bg-panel" data-testid={testId} open={open}>
      <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 select-none [&::-webkit-details-marker]:hidden">
        <ChevronRight size={15} aria-hidden className="shrink-0 text-faint transition-transform group-open:rotate-90" />
        <span className="min-w-0 flex-1">
          <span className="block text-base font-medium">{title}</span>
          {hint && <span className="block text-sm text-faint">{hint}</span>}
        </span>
      </summary>
      <div className="space-y-4 border-t border-line px-4 py-4">{children}</div>
    </details>
  )
}

/** Labelled block, not a `<label>`: holds pickers and button rows. */
export function Block({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <p className="text-base font-medium text-fg">{label}</p>
      {children}
      {hint && <p className="text-sm text-faint">{hint}</p>}
    </div>
  )
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={cn(
        'rounded-full border px-3 py-1.5 text-base transition-colors',
        on ? 'border-accent bg-accent-soft text-accent' : 'border-line text-muted hover:bg-elevated',
      )}
    >
      {children}
    </button>
  )
}

/** 나만 / 모두에게; for a shared original, whether copies read its instructions. */
export function AgentSharing({ draft, onChange }: { draft: Agent; onChange: (next: Agent) => void }) {
  const t = useT()
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5">
        {(
          [
            { id: 'private', label: t('나만 사용'), icon: Lock },
            { id: 'org', label: t('우리 조직'), icon: Globe },
          ] as const
        ).map((o) => {
          const Icon = o.icon
          return (
            <button
              key={o.id}
              type="button"
              aria-pressed={draft.visibility === o.id}
              onClick={() => onChange({ ...draft, visibility: o.id })}
              className={cn(
                'flex items-center gap-1.5 rounded-control border px-2.5 py-1.5 text-base transition-colors',
                draft.visibility === o.id ? 'border-accent bg-accent-soft text-accent' : 'border-line text-muted hover:bg-elevated',
              )}
            >
              <Icon size={13} />
              {o.label}
            </button>
          )
        })}
      </div>
      <p className="text-sm text-faint">
        {t('공유하면 로그인한 모든 사용자가 스토어에서 복사할 수 있습니다.')}
      </p>
      {draft.visibility === 'org' && draft.hasKnowledge && (
        <label className="flex cursor-pointer items-start gap-3 rounded-control border border-line px-3 py-2" data-testid="share-files">
          <input
            type="checkbox"
            checked={draft.shareKnowledge}
            onChange={(e) => onChange({ ...draft, shareKnowledge: e.target.checked })}
            className="mt-1 size-4 accent-[var(--accent)]"
          />
          <span className="min-w-0">
            <span className="text-base">{t('첨부한 자료로도 답변')}</span>
            <span className="block text-sm text-muted">
              {draft.shareKnowledge
                ? t('다른 사람은 파일을 열거나 내려받을 수 없지만, 답변에 자료 내용이 인용됩니다.')
                : t('선택하지 않으면 다른 사람은 자료 없이 답변을 받습니다.')}
            </span>
          </span>
        </label>
      )}
      {(draft.visibility !== 'org' || draft.shareMode !== 'sealed') && (draft.sealedCopies ?? 0) > 0 && (
        <p role="alert" className="text-sm text-warn" data-testid="share-stops-copies">
          {t.n('내용 비공개 사본 {n}개가 이 에이전트로 동작하고 있습니다. 공유를 해제하면 더 이상 사용할 수 없습니다.', draft.sealedCopies ?? 0)}
        </p>
      )}
      {draft.visibility === 'org' && !draft.sealed && (
        <div className="space-y-2">
          {(
            [
              { id: 'open', label: t('복사 및 편집 허용'), note: [t('복사본에 지침이 포함되며, 복사한 사람이 자유롭게 수정할 수 있습니다.')] },
              {
                id: 'sealed',
                label: t('복사만 허용 · 내용 비공개'),
                note: [
                  t('복사본은 편집할 수 없으며, 내 원본의 지침에 따라 동작합니다.'),
                  t('복사한 사람은 실행과 삭제만 할 수 있습니다. 내가 원본을 수정하면 복사본에도 반영됩니다.'),
                ],
              },
            ] as const
          ).map((o) => (
            <label key={o.id} className="flex cursor-pointer items-start gap-3 rounded-control border border-line px-3 py-2">
              <input
                type="radio"
                name={`share-mode-${draft.id}`}
                checked={draft.shareMode === o.id}
                onChange={() => onChange({ ...draft, shareMode: o.id })}
                className="mt-1 size-4 accent-[var(--accent)]"
              />
              <span className="min-w-0">
                <span className="text-base">{o.label}</span>
                {o.note.map((line) => (
                  <span key={line} className="block text-sm text-muted">
                    {line}
                  </span>
                ))}
              </span>
            </label>
          ))}
        </div>
      )}
    </div>
  )
}

/** Languages offered by code (`services/output_language.LANGUAGES`); any other is typed in. */
const LANGUAGES: { id: string; label: string }[] = [
  { id: 'ko', label: '한국어' },
  { id: 'en', label: 'English' },
  { id: 'ja', label: '日本語' },
  { id: 'zh', label: '中文' },
]

/** 출력 언어: 자동 (the request's), one of the codes, or a language typed in. */
function OutputLanguageField({ value, onChange }: { value: string; onChange: (next: string) => void }) {
  const t = useT()
  const coded = value === 'auto' || LANGUAGES.some((l) => l.id === value)
  const [typing, setTyping] = useState(!coded)
  return (
    <Field
      label={t('출력 언어')}
      hint={t('요청에서 다른 언어를 지정하지 않으면 답변과 문서를 이 언어로 작성합니다.')}
    >
      <div className="space-y-1.5">
        <Select
          data-testid="agent-output-language"
          value={typing ? 'other' : value}
          onChange={(e) => {
            const next = e.target.value
            setTyping(next === 'other')
            onChange(next === 'other' ? '' : next)
          }}
        >
          <option value="auto">{t('자동 (요청한 언어)')}</option>
          {LANGUAGES.map((l) => (
            <option key={l.id} value={l.id}>
              {l.label}
            </option>
          ))}
          <option value="other">{t('직접 입력')}</option>
        </Select>
        {typing && (
          <Input
            data-testid="agent-output-language-other"
            aria-label={t('언어 이름')}
            value={value === 'auto' ? '' : value}
            maxLength={40}
            onChange={(e) => onChange(e.target.value.slice(0, 40))}
            placeholder={t('예: 베트남어, 독일어')}
          />
        )}
      </div>
    </Field>
  )
}

const COLORS = ['#5b53e8', '#2563eb', '#0f766e', '#334155', '#ea580c', '#db2777', '#7c3aed', '#0369a1']

/** Form group each refusal points to. */
const PLACE_TESTID: Record<AgentErrorPlace, string> = {
  name: 'agent-form',
  gap: 'agent-gap-group',
  settings: 'agent-settings-group',
  output: 'agent-output-group',
  tools: 'agent-tools-group',
  advanced: 'agent-more-group',
  process: 'agent-process',
}

/** Agent form for create (blank or 「에이전트로 저장」) and edit; nothing saved before 저장. */
export function AgentForm({
  initial,
  creating,
  onSaved,
  onCancel,
  aboveBottomBar = false,
  initialProcess,
  draftFiles = [],
  addedPrompt = '',
}: {
  initial: Agent
  creating: boolean
  onSaved: (saved: Agent) => void
  onCancel?: () => void
  /** Phone action bar below: save bar stops above it. */
  aboveBottomBar?: boolean
  /** 「에이전트로 저장」: the 진행 과정 the conversation suggests. */
  initialProcess?: ProcessDraft
  /** 「에이전트로 저장」: the conversation's files, offered for the agent's shelf. */
  draftFiles?: { id: string; name: string; size: number }[]
  /** 「에이전트로 저장」: the 지시 section distilled after the form opened, added once. */
  addedPrompt?: string
}) {
  const t = useT()
  const agents = useStore((s) => s.agents)
  const models = useStore((s) => s.models)
  const modelByKind = useStore((s) => s.modelByKind)
  const modelsLoading = useStore((s) => s.modelsLoading)
  const loadModels = useStore((s) => s.loadModels)
  const skills = useStore((s) => s.skills)
  const skillStore = useStore((s) => s.skillStore)
  const skillStoreLoaded = useStore((s) => s.skillStoreLoaded)
  const loadSkillStore = useStore((s) => s.loadSkillStore)
  const installSkill = useStore((s) => s.installSkill)
  const availableTools = useStore((s) => s.availableTools)
  const upsertAgent = useStore((s) => s.upsertAgent)
  const loadWorkspace = useStore((s) => s.loadWorkspace)

  const [draft, setDraft] = useState<Agent>(initial)
  // The draft as of the last edit: a save waiting on an official skill's add reads it.
  const draftRef = useRef(draft)
  useLayoutEffect(() => {
    draftRef.current = draft
  }, [draft])
  // Official skills being added: a save waits for them, so the agent keeps them.
  const adding = useRef(new Set<Promise<unknown>>())
  // A screen a kept skill needs, kept on when clicked; said under the screens.
  const [heldScreen, setHeldScreen] = useState<{ kind: SessionKind; skills: string[] } | null>(null)
  // Set once created: a first knowledge file saves early.
  const [savedId, setSavedId] = useState<string | null>(creating ? null : initial.id)
  const [editingSlug, setEditingSlug] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const [nameError, setNameError] = useState<string | null>(null)
  // Agent a lost first save made: offered instead of saving again.
  const [twin, setTwin] = useState<Agent | null>(null)
  // 빠진 정보 질문 fields a save stopped on, by question id.
  const [gapErrors, setGapErrors] = useState<Record<string, GapProblem>>({})
  const formRef = useRef<HTMLFormElement>(null)
  // Opened once, from the skills it starts with; a toggle inside never closes it.
  const [skillsOpen] = useState(() => initial.activeSkillIds.length > 0 || undefined)
  const [baseline, setBaseline] = useState<ProcessDraft>(() => initialProcess ?? processOf(initial))
  const [process, setProcess] = useState<ProcessDraft>(baseline)
  const [processSaved, setProcessSaved] = useState(!creating)
  const processDirty = !processSaved || JSON.stringify(process) !== JSON.stringify(baseline)
  const [keepFiles, setKeepFiles] = useState<string[]>(() => draftFiles.map((f) => f.id))
  const catalogue = useProcessCatalogue()
  const templateCatalogue = useTemplateCatalogue()
  const detectorLabels = Object.fromEntries((catalogue?.gapDetectors ?? []).map((d) => [d.name, d.label]))
  const nameRef = useRef<HTMLInputElement>(null)

  const draftSlug = slugify(draft.slug || draft.name)
  const slugTaken = agents.some((a) => a.id !== draft.id && a.slug === draftSlug)
  const offered = agentKinds(draft)
  const pickedBase = process.mode === 'base' ? catalogue?.bases.find((b) => b.key === process.base) : undefined
  const surface: SessionKind = draft.surface ?? offered[0] ?? 'chat'
  // What an unpinned agent runs on here: the surface's model (the person's pick, else the admin's).
  const surfaceDefault = models.find((m) => m.id === modelByKind[surface])
  // Retired formats stay selectable only where already set.
  const formats = DOC_FORMATS.filter((f) => !RETIRED_FORMATS.includes(f.id) || f.id === initial.docFormat)
  // Typed since the last save (a suggested 진행 과정 alone is not): links and tab close ask first.
  const [touched, setTouched] = useState(false)
  useMarkUnsaved('agent-form', touched || JSON.stringify(process) !== JSON.stringify(baseline))
  // The share dialog saves on its own: this form follows it.
  useEffect(() => {
    if (creating) return
    setDraft((d) => ({
      ...d, visibility: initial.visibility, shareMode: initial.shareMode, shareKnowledge: initial.shareKnowledge,
    }))
  }, [creating, initial.visibility, initial.shareMode, initial.shareKnowledge])
  const edit = (next: Agent) => {
    setDone(false)
    setTouched(true)
    draftRef.current = next
    setDraft(next)
  }

  // Official skills, offered in the pickers before any is added (as the chat's 「+ › 스킬」).
  useEffect(() => {
    if (!skillStoreLoaded) void loadSkillStore()
  }, [skillStoreLoaded, loadSkillStore])
  const addOfficial = useCallback(
    (storeId: string) => {
      const added = (async () => {
        try {
          await installSkill(storeId)
        } catch {
          setError(t('스킬을 추가하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
          return null
        }
        return useStore.getState().skills.find((mine) => mine.originId === storeId)?.id ?? null
      })()
      adding.current.add(added)
      void added.finally(() => adding.current.delete(added))
      return added
    },
    [installSkill, t],
  )

  // Late distillation: appended below what's written.
  const added = useRef('')
  useEffect(() => {
    if (!addedPrompt || added.current === addedPrompt) return
    added.current = addedPrompt
    setDraft((d) =>
      d.systemPrompt.includes(addedPrompt)
        ? d
        : { ...d, systemPrompt: d.systemPrompt.trim() ? `${d.systemPrompt.trimEnd()}\n\n${addedPrompt}` : addedPrompt },
    )
  }, [addedPrompt])

  /** Opens and scrolls to the part a refusal points to. */
  const reveal = useCallback((place: AgentErrorPlace | undefined, focusId?: string) => {
    if (!place) return
    if (place === 'name') {
      nameRef.current?.focus()
      return
    }
    const box = formRef.current?.querySelector<HTMLElement>(`[data-testid="${PLACE_TESTID[place]}"]`)
    if (box instanceof HTMLDetailsElement) box.open = true
    // After opening, so the field can focus.
    window.requestAnimationFrame(() => {
      const field = focusId ? document.getElementById(focusId) : null
      ;(field ?? box)?.scrollIntoView({ block: 'center' })
      field?.focus()
    })
  }, [])

  const persist = useCallback(async (): Promise<Agent | null> => {
    if (adding.current.size > 0) {
      setSaving(true)
      // The picker takes the copy before this resumes (its handler was attached first).
      await Promise.allSettled([...adding.current])
      setSaving(false)
    }
    let draft = draftRef.current
    const draftSlug = slugify(draft.slug || draft.name)
    if (!draft.name.trim()) {
      setNameError(t('이름을 입력하세요.'))
      nameRef.current?.focus()
      return null
    }
    // Questions checked first, errors beside each field, never as codes.
    const gaps = gapProblems(draft.gapQuestions ?? [])
    setGapErrors(gaps)
    const firstGap = (draft.gapQuestions ?? []).find((q) => gaps[q.id])
    if (firstGap) {
      setError(t('빠진 정보 질문에 입력하지 않은 항목이 있습니다. * 표시된 항목을 입력하세요.'))
      reveal('gap', gapFieldId(firstGap.id, gaps[firstGap.id].field))
      return null
    }
    setSaving(true)
    setError(null)
    try {
      // Store skills in the draft (「이 스킬로 에이전트 만들기」) installed now, their copies kept.
      const pending = [...new Set([...draft.activeSkillIds, ...(draft.skillIds ?? [])])].filter(
        (id) => !useStore.getState().skills.some((mine) => mine.id === id),
      )
      for (const id of pending.filter((x) => useStore.getState().skillStore.some((row) => row.id === x))) {
        const copy = await addOfficial(id)
        if (!copy) return null
        const swap = (ids: string[]) => [...new Set(ids.map((x) => (x === id ? copy : x)))]
        draft = { ...draft, activeSkillIds: swap(draft.activeSkillIds), skillIds: draft.skillIds && swap(draft.skillIds) }
      }
      if (pending.length > 0) {
        draftRef.current = draft
        setDraft(draft)
      }
      // On/off switch lives in the detail header; never overridden here.
      const live = useStore.getState().agents.find((a) => a.id === draft.id)
      // First save carries the 진행 과정: a refused one leaves no half-made agent.
      const first = creating && !savedId && processDirty
      const saved = await upsertAgent(
        {
          ...draft,
          enabled: live?.enabled ?? draft.enabled,
          slug: draftSlug,
          updatedAt: new Date().toISOString(),
        },
        first ? processPayload(process) : undefined,
      )
      if (first) {
        setBaseline(process)
        setProcessSaved(true)
      }
      setDraft((d) => ({ ...d, id: saved.id, slug: saved.slug }))
      setSavedId(saved.id)
      return saved
    } catch (err) {
      // Retried first save: handle taken by that save's agent — offer it, not 「이미 쓰는 핸들」.
      if (creating && !savedId && errorCode(err) === 'slug_taken') {
        const twin = await justMadeTwin(draftSlug, loadWorkspace)
        if (twin) {
          setTwin(twin)
          return null
        }
      }
      const said = agentSaveError(err, t('저장하지 못했습니다. 입력한 내용을 확인하세요.'))
      setError(t(said.message))
      reveal(said.place)
      return null
    } finally {
      setSaving(false)
    }
  }, [upsertAgent, t, reveal, creating, savedId, loadWorkspace, processDirty, process, addOfficial])

  const save = async () => {
    // Saved with the agent on its first save (`persist`).
    const processAfter = processDirty && !(creating && !savedId)
    const saved = await persist()
    if (!saved) return
    setSaving(true)
    try {
      if (processAfter) {
        try {
          const out = await processApi.put(saved.id, processPayload(process))
          setBaseline(process)
          setProcessSaved(true)
          if (out.warnings?.length) setError(out.warnings.map((w) => t(w.message)).join(' '))
        } catch (err) {
          const said = agentSaveError(err, t('진행 과정을 저장하지 못했습니다. 단계를 확인하세요.'))
          setError(t(said.message))
          reveal(said.place ?? 'process')
          return
        }
      }
      if (keepFiles.length > 0) {
        try {
          await agentsApi.knowledge.fromFiles(saved.id, keepFiles)
          setKeepFiles([])
        } catch (err) {
          setError(errorMessage(err, t('대화의 파일을 자료에 추가하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
        }
      }
      await loadWorkspace()
    } finally {
      setSaving(false)
    }
    setTouched(false)
    setDone(true)
    onSaved(useStore.getState().agents.find((a) => a.id === saved.id) ?? saved)
  }

  // Stable: knowledge list reloads on change.
  const knowledgeChanged = useCallback(
    (hasKnowledge: boolean) => {
      setDraft((d) => (d.hasKnowledge === hasKnowledge ? d : { ...d, hasKnowledge }))
      // Refresh composer's agents only when the saved list differs.
      const stored = useStore.getState().agents.find((a) => a.id === savedId)
      if (savedId && stored?.hasKnowledge !== hasKnowledge) void loadWorkspace()
    },
    [loadWorkspace, savedId],
  )

  const needAgent = useCallback(async () => (await persist())?.id ?? null, [persist])

  return (
    <form
      ref={formRef}
      className="space-y-5"
      data-testid="agent-form"
      onSubmit={(e) => {
        e.preventDefault()
        void save()
      }}
    >
      {error && (
        <p role="status" className="rounded-control border border-danger/30 bg-danger/5 px-3 py-2 text-base text-danger">
          {error}
        </p>
      )}
      {twin && (
        <div
          role="alert"
          data-testid="agent-twin"
          className="flex flex-wrap items-center gap-2 rounded-control border border-warn/40 bg-warn/5 px-3 py-2 text-base text-fg"
        >
          <span className="min-w-0 flex-1 max-sm:basis-32">{t('같은 이름의 에이전트를 방금 만들었습니다.')}</span>
          <Button type="button" size="sm" variant="primary" onClick={() => onSaved(twin)}>
            {t('열기')}
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={() => {
              setTwin(null)
              nameRef.current?.focus()
              nameRef.current?.select()
            }}
          >
            {t('다른 이름 사용')}
          </Button>
        </div>
      )}

      <div className="space-y-1.5">
        <Field label={t('이름')}>
          <Input
            ref={nameRef}
            value={draft.name}
            maxLength={NAME_LIMIT}
            aria-required
            aria-invalid={nameError ? true : undefined}
            onChange={(e) => {
              setNameError(null)
              setTwin(null)
              edit({ ...draft, name: e.target.value })
            }}
            placeholder={t('예: 기술 검토 도우미')}
          />
        </Field>
        {nameError && (
          <p role="alert" className="text-sm text-danger">
            {nameError}
          </p>
        )}
        {/* Handle follows the name until edited. */}
        {editingSlug ? (
          <Field label={t('핸들')} hint={t('입력창의 「+ › 에이전트」 메뉴와 목록에 표시되는 이름입니다.')}>
            <Input
              value={draft.slug}
              aria-invalid={slugTaken || undefined}
              onChange={(e) => edit({ ...draft, slug: e.target.value })}
              placeholder={draftSlug}
              className="font-mono"
            />
          </Field>
        ) : draft.name.trim() || draft.slug ? (
          <p className="flex items-center gap-2 text-sm text-faint">
            <span className="font-mono">@{draftSlug}</span>
            <button type="button" className="text-accent hover:underline" onClick={() => setEditingSlug(true)}>
              {t('바꾸기')}
            </button>
          </p>
        ) : null}
        {slugTaken && (
          <p role="alert" className="text-sm text-danger">
            {t('이미 사용 중인 핸들입니다. 다른 핸들을 입력하세요.')}
          </p>
        )}
      </div>

      <Field label={t('한 줄 설명')}>
        <Input
          value={draft.description}
          onChange={(e) => edit({ ...draft, description: e.target.value })}
          placeholder={t('예: 논문 초안을 학회 심사 기준으로 검토합니다')}
        />
      </Field>

      <Field
        label={t('지침')}
        hint={t('항상 따를 역할과 규칙입니다. [채팅에서]·[보고서에서] 줄 아래의 내용은 해당 화면에만 적용됩니다.')}
      >
        <Textarea
          rows={7}
          value={draft.systemPrompt}
          onChange={(e) => edit({ ...draft, systemPrompt: e.target.value })}
          placeholder={t('예: 당신은 학회 심사위원입니다. 기여·방법·실험으로 나누어 문제점을 근거와 함께 지적하세요.')}
        />
      </Field>

      <ProcessSection
        agent={{ ...draft, id: savedId ?? '' }}
        value={process}
        surface={surface}
        onSurface={(next) => {
          const before = draft
          edit({ ...withinKinds(draft, draft.kinds.includes(next) ? draft.kinds : [...draft.kinds, next]), surface: next })
          // Pre-switch state, for undo.
          return () => {
            setDone(false)
            setDraft((d) => ({
              ...d,
              kinds: before.kinds,
              surface: before.surface,
              renderTemplateId: before.renderTemplateId,
              docFormat: before.docFormat,
            }))
          }
        }}
        onChange={(next) => {
          setDone(false)
          setProcess(next)
        }}
        questions={draft.gapQuestions ?? undefined}
        onAskQuestions={() => {
          const rows = draft.gapQuestions ?? draft.baseQuestions ?? []
          const taken = new Set(rows.map((r) => r.id))
          let n = rows.length + 1
          while (taken.has(`q${n}`)) n += 1
          const fresh = { id: `q${n}`, label: '', question: '', why: '', placeholder: '', detector: { type: 'keyword' as const, words: [] } }
          edit({ ...draft, gapQuestions: [...rows, fresh] })
          reveal('gap', gapFieldId(fresh.id, 'question'))
        }}
      />

      {templateCatalogue && (offered.includes('report') || pickedBase?.surface === 'report') && (
        <Group
          title={t('세부 설정')}
          hint={`${t('진행 과정의 계산·검사·목차')} · ${draft.processSettings ? t('이 에이전트의 별도 설정 사용') : t('문서 형식 설정 사용')}`}
          testId="agent-settings-group"
        >
          <label className="flex items-start gap-2 text-base">
            <input
              type="checkbox"
              className="mt-1 size-4 accent-[var(--accent)]"
              checked={!!draft.processSettings}
              onChange={(e) =>
                edit({
                  ...draft,
                  processSettings: e.target.checked
                    ? fullSettings(draft.inheritedSettings ?? templateCatalogue.process.defaults, null)
                    : null,
                })
              }
            />
            <span>
              {t('이 에이전트에 별도로 설정')}
              <span className="block text-sm text-muted">
                {t('켜면 문서 형식의 계산·검사·구조를 이 에이전트에 맞게 변경할 수 있습니다.')}
              </span>
            </span>
          </label>
          {draft.processSettings && (
            <ProcessSettingsEditor
              value={fullSettings(draft.inheritedSettings ?? templateCatalogue.process.defaults, draft.processSettings)}
              catalogue={templateCatalogue.process}
              onChange={(next) => edit({ ...draft, processSettings: next })}
            />
          )}
        </Group>
      )}

      <Group
        title={t('빠진 정보 질문')}
        hint={t('자료에 없으면 작성하기 전에 물어볼 내용입니다. 한 번에 최대 4개까지 질문합니다.')}
        testId="agent-gap-group"
        open={(draft.gapQuestions?.length ?? 0) > 0 || undefined}
      >
        <InheritedQuestions rows={draft.inheritedQuestions ?? []} labels={detectorLabels} />
        <GapQuestionsEditor
          value={draft.gapQuestions ?? draft.baseQuestions ?? []}
          detectors={catalogue?.gapDetectors ?? []}
          problems={gapErrors}
          onChange={(next) => {
            // Filled field drops its missing note.
            if (Object.keys(gapErrors).length > 0) {
              const still = gapProblems(next)
              setGapErrors(Object.fromEntries(Object.entries(still).filter(([id]) => id in gapErrors)))
            }
            edit({ ...draft, gapQuestions: next })
          }}
        />
      </Group>

      <div className="space-y-2" data-testid="agent-advanced">
        <p className="text-sm font-semibold text-faint">{t('추가 설정')}</p>

        <Group
          title={t('형식·디자인')}
          hint={t('양식 파일이 없으면 디자인 지침을 따릅니다')}
          testId="agent-output-group"
        >
          {offered.includes('report') && process.mode !== 'base' && (
            <Field label={t('문서 형식')} hint={t('보고서의 머리 항목·절 규칙·빈칸을 고정합니다.')}>
              <Select value={draft.docFormat ?? ''} onChange={(e) => edit({ ...draft, docFormat: e.target.value || null })}>
                <option value="">{t('요청에 따라')}</option>
                {formats.map((f) => (
                  <option key={f.id} value={f.id}>
                    {t(f.label)}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label={t('기본 양식 파일')} hint={t('프로젝트 양식보다 우선하며, 대화에 양식을 첨부하면 첨부한 양식을 먼저 적용합니다. 비워 둔 항목에는 기본 구조와 디자인을 사용합니다.')}>
            <FormFilesField
              value={draft.formFiles ?? {}}
              onSet={(kind, row) => edit({ ...draft, formFiles: { ...(draft.formFiles ?? {}), [kind]: row ? row.id : null } })}
            />
          </Field>
          <Field label={t('디자인 지침')} hint={t('프로젝트의 디자인 지침보다 우선 적용됩니다.')}>
            <DesignBriefField
              value={draft.designBrief ?? ''}
              onChange={(value) => edit({ ...draft, designBrief: value })}
              label={t('디자인 지침')}
            />
          </Field>
        </Group>

        <Group title={t('대화 시작')} hint={t('사용법, 시작 문장, 담당 부서·연락처')}>
          <Field label={t('사용법')} hint={t('대화 첫 화면에 표시되는 안내입니다.')}>
            <Textarea
              rows={3}
              value={draft.guide}
              onChange={(e) => edit({ ...draft, guide: e.target.value.slice(0, 2000) })}
              placeholder={t('예: 논문 PDF를 첨부하고 어느 학회 기준인지 알려 주세요. 리뷰어 관점에서 검토합니다.')}
            />
          </Field>
          <Field label={t('시작 문장')} hint={t('한 줄에 하나씩, 최대 6개까지 입력합니다. 누르면 그대로 전송됩니다.')}>
            <Textarea
              rows={4}
              value={draft.starters.join('\n')}
              onChange={(e) => edit({ ...draft, starters: e.target.value.split('\n').slice(0, 6) })}
              placeholder={t('첨부한 논문을 리뷰어 관점에서 검토해 주세요')}
            />
          </Field>
          <Field
            label={t('담당 부서·연락처')}
            hint={t('자료로 답변할 수 없을 때 입력한 그대로 안내합니다.')}
          >
            <Input
              value={draft.contact ?? ''}
              maxLength={300}
              onChange={(e) => edit({ ...draft, contact: e.target.value.slice(0, 300) })}
              placeholder={t('예: 학사지원팀 02-760-1234, haksa@example.ac.kr')}
            />
          </Field>
        </Group>

        <Group
          title={t('자료')}
          hint={t('답변할 때 검색하는 파일과 웹 페이지')}
          open={draftFiles.length > 0 || undefined}
          testId="agent-knowledge-group"
        >
          {draftFiles.length > 0 && (
            <fieldset className="space-y-1.5" data-testid="draft-files">
              <legend className="mb-1 text-base font-medium">{t('이 대화의 파일을 자료로 함께 저장')}</legend>
              {draftFiles.map((f) => (
                <label key={f.id} className="flex items-center gap-2 text-base">
                  <input
                    type="checkbox"
                    className="size-4 accent-[var(--accent)]"
                    checked={keepFiles.includes(f.id)}
                    onChange={() =>
                      setKeepFiles((ids) => (ids.includes(f.id) ? ids.filter((x) => x !== f.id) : [...ids, f.id]))
                    }
                  />
                  <span className="min-w-0 truncate">{f.name}</span>
                </label>
              ))}
            </fieldset>
          )}
          <AgentKnowledge agentId={savedId} onNeedAgent={needAgent} onKnowledgeChange={knowledgeChanged} />
        </Group>

        <Group
          title={t('스킬과 도구')}
          hint={t('항상 사용할 스킬과 필요할 때 사용할 스킬·도구')}
          testId="agent-tools-group"
          open={skillsOpen}
        >
          <Block label={t('스킬')}>
            <AgentSkillList
              skillIds={draft.skillIds}
              activeSkillIds={draft.activeSkillIds}
              onChange={({ skillIds, activeSkillIds }) => {
                const store = useStore.getState()
                const known = [...store.skills, ...store.skillStore]
                edit(withSkillSurface({ ...draftRef.current, skillIds }, activeSkillIds, known))
              }}
              skills={skills}
              store={skillStore}
              onInstall={addOfficial}
            />
            <OffSurfaceNote ids={[...new Set([...draft.activeSkillIds, ...(draft.skillIds ?? [])])]} skills={skills} surfaces={offered} />
            <StartSurfaceNote ids={draft.activeSkillIds} skills={skills} surfaces={offered} start={surface} />
          </Block>
          <Block label={t('도구')}>
            <ToolPicker
              value={draft.tools}
              onChange={(tools) => edit({ ...draft, tools })}
              tools={availableTools}
              hasKnowledge={draft.hasKnowledge}
            />
          </Block>
        </Group>

        <Group title={t('고급')} hint={t('사용할 화면, 모델, 출력 언어, 웹 검색, 메모리, 다양성, 색')} testId="agent-more-group">
          <Block label={t('사용할 화면')} hint={t('선택한 화면의 「+」 메뉴에서 먼저 표시됩니다.')}>
            <div className="flex flex-wrap gap-1.5">
              {kindOrder.map((k) => {
                const on = draft.kinds.includes(k)
                return (
                  <Chip
                    key={k}
                    on={on}
                    onClick={() => {
                      if (on) {
                        const rest = draft.kinds.filter((x) => x !== k)
                        const before = skillsOffSurface(draft.activeSkillIds, skills, offered).map((s) => s.id)
                        const lost = skillsOffSurface(draft.activeSkillIds, skills, agentKinds({ kinds: rest }))
                          .filter((s) => !before.includes(s.id))
                        if (lost.length > 0) {
                          setHeldScreen({ kind: k, skills: lost.map((s) => s.name) })
                          return
                        }
                      }
                      setHeldScreen(null)
                      edit(
                        on
                          ? withinKinds(draft, draft.kinds.filter((x) => x !== k))
                          : // A screen added while none is chosen to open on: the agent opens there.
                            { ...withinKinds(draft, [...draft.kinds, k]), surface: draft.surface ?? k },
                      )
                    }}
                  >
                    {t(kindMeta[k].label)}
                  </Chip>
                )
              })}
            </div>
            {heldScreen && draft.kinds.includes(heldScreen.kind) && (
              <p role="status" data-testid="screen-held" className="text-sm text-muted">
                {t('{skills} 스킬이 {screen} 화면에서 작동하므로 {screen} 화면은 끌 수 없습니다. 끄려면 스킬을 먼저 제거하세요.')
                  .replace('{skills}', heldScreen.skills.map((name) => `「${name}」`).join(', '))
                  .replaceAll('{screen}', t(kindMeta[heldScreen.kind].label))}
              </p>
            )}
          </Block>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('처음 여는 화면')}>
              <Select value={draft.surface ?? ''} onChange={(e) => edit({ ...draft, surface: (e.target.value || null) as SessionKind | null })}>
                <option value="">{t('첫 번째 화면')}</option>
                {offered.map((k) => (
                  <option key={k} value={k}>
                    {t(kindMeta[k].label)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t('모델')}>
              {models.length === 0 ? (
                // Only this field waits for the list; failure says so, retryable.
                <ResourceStatus
                  compact
                  resource={{
                    status: modelsLoading ? 'loading' : 'error',
                    slow: false,
                    reload: () => void loadModels(),
                  }}
                  label={t('모델 목록을 불러오는 중…')}
                  failed={t('모델 목록을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')}
                />
              ) : (
                <Select
                  value={draft.model}
                  onChange={(e) => edit({ ...draft, model: e.target.value })}
                >
                  {/* Saved empty: the agent keeps following the surface's default as it changes. */}
                  <option value="">
                    {surfaceDefault ? t('기본 모델 ({name})').replace('{name}', surfaceDefault.label) : t('기본 모델')}
                  </option>
                  {models.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <OutputLanguageField
              value={draft.outputLanguage ?? 'auto'}
              onChange={(outputLanguage) => edit({ ...draft, outputLanguage: outputLanguage || 'auto' })}
            />
            <Field label={t('웹 검색 기본값')} hint={t('입력창에서 메시지마다 변경할 수 있습니다.')}>
              <Select
                data-testid="agent-web-search-default"
                value={draft.webSearchDefault ?? 'auto'}
                onChange={(e) => edit({ ...draft, webSearchDefault: e.target.value as WebSearchMode })}
              >
                <option value="auto">{t('자동')}</option>
                <option value="on">{t('항상')}</option>
                <option value="off">{t('끔')}</option>
              </Select>
            </Field>
            <Field
              label={`${t('다양성')} — ${draft.temperature}`}
              hint={t('낮을수록 일관되게, 높을수록 다양하게 답변합니다. 대화 화면에만 적용됩니다.')}
            >
              <input
                type="range"
                min={0}
                max={1}
                step={0.1}
                value={draft.temperature}
                onChange={(e) => edit({ ...draft, temperature: Number(e.target.value) })}
                className="h-9 w-full accent-[var(--accent)]"
              />
            </Field>
            <Block label={t('색')}>
              <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label={t('색')}>
                {COLORS.map((c) => (
                  <button
                    key={c}
                    type="button"
                    role="radio"
                    aria-checked={draft.color === c}
                    aria-label={c}
                    onClick={() => edit({ ...draft, color: c })}
                    className={cn('size-7 rounded-full border-2', draft.color === c ? 'border-fg' : 'border-transparent')}
                    style={{ backgroundColor: c }}
                  />
                ))}
              </div>
            </Block>
          </div>
          <label className="flex items-start gap-2 text-base">
            <input
              type="checkbox"
              data-testid="agent-use-memory"
              className="mt-1 size-4 accent-[var(--accent)]"
              checked={draft.useMemory ?? true}
              onChange={(e) => edit({ ...draft, useMemory: e.target.checked })}
            />
            <span>
              <span className="block">{t('메모리 사용')}</span>
              <span className="block text-sm text-faint">
                {t('끄면 내 메모리를 참고하지 않으며, 새로 저장하지도 않습니다.')}
              </span>
            </span>
          </label>
        </Group>

        <Group title={t('공유')} hint={draft.visibility === 'org' ? t('우리 조직') : t('나만 사용')}>
          <AgentSharing draft={draft} onChange={edit} />
        </Group>
      </div>

      <div className={cn('sticky bottom-0 z-10 -mx-4 flex items-center justify-end gap-2 border-t border-line bg-bg px-4 py-3 sm:-mx-6 sm:px-6', aboveBottomBar && 'max-sm:bottom-[4.25rem]')}>
        {done && !creating && (
          <span role="status" className="mr-auto text-sm text-success">
            {t('저장했습니다.')}
          </span>
        )}
        {onCancel && (
          <Button type="button" onClick={onCancel}>
            {t('취소')}
          </Button>
        )}
        <Button type="submit" variant="primary" disabled={saving || slugTaken}>
          {saving ? t('저장 중…') : creating && !savedId ? t('만들기') : t('저장')}
        </Button>
      </div>
    </form>
  )
}

/** My agent with `slug` made in the last ten minutes, fresh from the server; else null. */
async function justMadeTwin(slug: string, reload: () => Promise<void>): Promise<Agent | null> {
  try {
    await reload()
  } catch {
    return null
  }
  const { agents, user } = useStore.getState()
  const recent = Date.now() - 10 * 60_000
  return (
    agents.find(
      (a) => a.slug === slug && a.ownerId === user?.id && new Date(a.updatedAt).getTime() >= recent,
    ) ?? null
  )
}
