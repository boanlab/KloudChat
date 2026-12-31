/** Report and slides turns read from their stream. */
import { errorMessage, streamRerun, streamSession } from '@/lib/api'
import type { FormKind, FormRole, WebSearchSetting } from '@/lib/api'
import { refusedBeforeWrite } from '@/lib/failures'
import { uid } from '@/lib/utils'
import type { DeckArtifact, ReportArtifact, ReportSection, SearchConsentAnswer, TurnOutput } from '@/types'
import { adoptServerId, beginRun, endRun, noop, openTarget, shownFor } from '@/store/conversations'
import { watchForDetachedDocument } from '@/store/detachedTurns'
import { turnReasoning } from '@/store/models'
import { tr } from '@/store/state'
import type { StoreGet, StoreSet } from '@/store/state'
import { appliedSkillsStep, runStarted, settleRun, toStep, upsertStep, withStage } from '@/store/steps'
import { CUT_OFF, STILL_WRITING, chargeCredits, patchMessage, setPending } from '@/store/turns'

export async function streamReport(
  set: StoreSet,
  get: StoreGet,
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

  // The document the person sees, sent with the turn.
  const opened = openTarget(get)
  // No draft shows while the file is written; it opens when done.
  // Approved outline spent; a new proposal arrives as its own event.
  if (gate.approve === true) setPending(set, sessionId, () => null)
  const targetId = gate.rerun
    ? (get().sessions.find((c) => c.id === sessionId)?.artifactId ?? draftId)
    : draftId
  set((s) => ({
    running: { ...s.running, [sessionId]: noop },
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? {
            ...c,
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
      patchMessage(set, sessionId, assistantId, (m) => ({ ...m, failure: 'stopped' }))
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
export async function streamDeck(
  set: StoreSet,
  get: StoreGet,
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

  // The document the person sees, sent with the turn.
  const opened = openTarget(get)
  // No draft shows while the file is written; it opens when done.
  // Approved outline spent; a new proposal arrives as its own event.
  if (gate.approve === true) setPending(set, sessionId, () => null)
  const targetId = gate.rerun
    ? (get().sessions.find((c) => c.id === sessionId)?.artifactId ?? draftId)
    : draftId
  set((s) => ({
    running: { ...s.running, [sessionId]: noop },
    sessions: s.sessions.map((c) =>
      c.id === sessionId
        ? {
            ...c,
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
      patchMessage(set, sessionId, assistantId, (m) => ({ ...m, failure: 'stopped' }))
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
