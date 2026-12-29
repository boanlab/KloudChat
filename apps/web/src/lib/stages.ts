/** Stage records as read: one status per row and the waiting card's place. */
import type { Message, PipelineRun, PipelineStage, Session, SessionKind } from '@/types'

/** What a row's icon says: ✓ done, ! findings, ? waiting, – skipped, ✕ failed. */
export type StageTone = 'done' | 'findings' | 'waiting' | 'skipped' | 'failed'

export function stageTone(stage: PipelineStage): StageTone {
  if (stage.status === 'failed') return 'failed'
  if (stage.status === 'waiting') return 'waiting'
  if (stage.status === 'skipped' || stage.status === 'cancelled') return 'skipped'
  if (stage.status === 'stopped') return 'findings'
  return (stage.evidence?.findings?.after?.length ?? 0) > 0 ? 'findings' : 'done'
}

/** Spoken name of each tone, for the icon's label. */
export const TONE_LABEL: Record<StageTone, string> = {
  done: '완료',
  findings: '확인할 내용 있음',
  waiting: '답변 대기',
  skipped: '해당 없음',
  failed: '실패',
}

/** Stored stage labels mapped to current names. */
const RENAMED: Record<string, string> = {
  route: '요청 확인',
}

/** A stage's name as the person reads it today. */
export function stageLabel(stage: Pick<PipelineStage, 'name' | 'label'>): string {
  return RENAMED[stage.name] ?? stage.label
}

/** Stored stage summaries mapped to current wording. */
const RENAMED_SUMMARY: Record<string, Record<string, string>> = {
  route: { '대화 답': '대화로 답변' },
}

export function stageSummary(stage: Pick<PipelineStage, 'name' | 'summary'>): string {
  const summary = stage.summary ?? ''
  return RENAMED_SUMMARY[stage.name]?.[summary] ?? summary
}

/** Skipped rows that were simply not needed, as against ones a stop or a cancel left unrun. */
export function notApplicable(stage: PipelineStage): boolean {
  return stage.status === 'skipped' && !/^stopped at |^cancel/.test(stage.reason ?? '')
}

type Kind = SessionKind

/** A planning pass: the run ended by offering its outline. */
function planned(run?: PipelineRun): boolean {
  if (asked(run)) return false
  return run?.flow === 'plan' ||
    !!run?.stages.some((s) => s.status === 'stopped' && /proposal offered/.test(s.reason ?? ''))
}

/** A planning pass that stopped to ask questions (stopped 「needs」), not to offer an outline. */
function asked(run?: PipelineRun): boolean {
  return !!run?.stages.some((s) => s.status === 'stopped' && /^needs\b/.test(s.reason ?? ''))
}

/** What the turn is doing, said as an outcome in progress: 「보고서 작성 중…」. */
export function doingPhrase(kind: Kind | undefined, run?: PipelineRun): string {
  if (planned(run)) return kind === 'slides' ? '구성 작성 중…' : '개요 작성 중…'
  if (run?.flow === 'revise') return '수정 중…'
  if (run?.flow === 'export') return '파일 만드는 중…'
  if (kind === 'report') return '보고서 작성 중…'
  if (kind === 'slides') return '슬라이드 만드는 중…'
  if (kind === 'image' || kind === 'av') return '만드는 중…'
  return '답변 작성 중…'
}

/** A revision that stopped before saving (nothing to remove, an ask-back): no new version. */
function unchanged(run?: PipelineRun): boolean {
  if (run?.flow !== 'revise') return false
  const save = run.stages.find((s) => s.name === 'revise-save')
  return !!save && save.status !== 'done'
}

/** What the finished turn did: 「보고서를 작성했습니다」. */
export function donePhrase(kind: Kind | undefined, run?: PipelineRun): string {
  if (planned(run)) return kind === 'slides' ? '구성을 제안했습니다' : '개요를 제안했습니다'
  if (asked(run) || run?.flow === 'pre' || run?.stages.some((s) => s.status === 'waiting')) return '확인할 내용을 질문했습니다'
  if (run?.flow === 'export') return '파일을 만들었습니다'
  if (unchanged(run)) return '변경된 내용이 없습니다'
  if (kind === 'report') return run?.flow === 'revise' ? '보고서를 수정했습니다' : '보고서를 작성했습니다'
  if (kind === 'slides') return run?.flow === 'revise' ? '슬라이드를 수정했습니다' : '슬라이드를 만들었습니다'
  if (kind === 'image' || kind === 'av') return '생성했습니다'
  return '답변했습니다'
}

/** What did not get finished: 「보고서를 완성하지 못했습니다」. */
export function failedPhrase(kind: Kind | undefined): string {
  if (kind === 'report') return '보고서를 완성하지 못했습니다'
  if (kind === 'slides') return '슬라이드를 완성하지 못했습니다'
  if (kind === 'image' || kind === 'av') return '생성하지 못했습니다'
  return '답변을 완료하지 못했습니다'
}

/** What the person is asked for while a run waits on them. */
export function waitingPhrase(kind: Kind | undefined, pending: { stage: string } | null | undefined): string {
  if (pending?.stage === 'clarify') return '질문에 답변하세요'
  if (pending?.stage === 'search') return '검색을 허용할지 선택하세요'
  if (pending?.stage === 'figures') return '이미지를 추가할지 선택하세요'
  return kind === 'slides' ? '구성을 확인하세요' : '개요를 확인하세요'
}

/** Seconds from the first stage's start to the last stage's end, when the records carry both. */
export function runSeconds(run: PipelineRun): number | null {
  const starts = run.stages.map((s) => Date.parse(s.startedAt ?? '')).filter((n) => !Number.isNaN(n))
  const ends = run.stages.map((s) => Date.parse(s.finishedAt ?? '')).filter((n) => !Number.isNaN(n))
  if (!starts.length || !ends.length) return null
  const seconds = Math.round((Math.max(...ends) - Math.min(...starts)) / 1000)
  return seconds > 0 ? seconds : null
}

/** Whether a stage has anything behind 「보기」. */
export function hasEvidence(stage: PipelineStage): boolean {
  const e = stage.evidence
  if (!e) return false
  return Boolean(
    e.computed?.length || e.computedBlock || e.findings?.before?.length || e.findings?.after?.length ||
      e.changes?.length || e.code?.length || e.questions?.length,
  )
}

/** Message holding the open question card: the last assistant message when its run waits on a clarify card. */
export function waitingCardMessageId(session: Session | undefined): string | null {
  if (!session || session.pending?.stage !== 'clarify') return null
  const last = [...session.messages].reverse().find((m: Message) => m.role === 'assistant')
  if (!last?.run) return null
  return last.run.stages.some((s) => s.status === 'waiting') ? last.id : null
}

export const FLOW_LABEL: Record<string, string> = {
  pre: '시작 전 확인',
  plan: '구성 작성',
  write: '작성',
  make: '만들기',
  revise: '내용 수정',
  finish: '답변 마무리',
  export: '내보내기',
}

/** Korean for the finding codes the check stages report; unknown codes show as they are. */
export const FINDING_LABEL: Record<string, string> = {
  ungrounded_value: '자료에 없는 값',
  ungrounded_number: '자료에 없는 수치',
  ungrounded_date: '자료에 없는 날짜',
  missing_fact: '빠진 정보',
  date_mismatch: '날짜 불일치',
  sum_mismatch: '합계 불일치',
  inconsistent_value: '값 불일치',
}

/** Errors the rerun endpoint answers with, in words. */
export const RERUN_ERROR: Record<string, string> = {
  run_not_found: '실행 기록을 찾을 수 없습니다.',
  stage_not_rerunnable: '이 단계부터 다시 만들 수 없습니다.',
  run_not_rerunnable: '이 작업은 특정 단계부터 다시 만들 수 없습니다.',
  session_busy: '다른 작업이 진행 중입니다. 완료된 뒤 다시 시도하세요.',
  insufficient_credits: '크레딧이 부족합니다.',
  model_unavailable: '이 작업에 사용한 모델은 현재 사용할 수 없습니다.',
}

/** Server `reason` (internal English) to a Korean sentence by pattern, else by status; raw text in details. */
const REASONS: [RegExp, string][] = [
  [/^stopped at /, '앞 단계가 중단되어 실행하지 않음'],
  [/timed? ?out|timeout/i, '시간 초과'],
  [/^cancel/, '중단됨'],
  [/no check skills|no code checks/, '연결된 검사 없음'],
  [/no document format/, '문서 형식이 지정되지 않음'],
  [/no pre-?pass/, '미리 계산할 항목 없음'],
  [/nothing to compute/, '계산할 항목 없음'],
  [/nothing changed|nothing rewritten/, '변경된 내용 없음'],
  [/no material to trace/, '대조할 자료 없음'],
  [/no submit blocks/, '제출용 답안 없음'],
  [/approved outline was given/, '승인한 구성을 그대로 사용'],
  [/approved outline is empty/, '승인한 구성이 비어 있음'],
  [/not the first draft/, '초안 작성 단계가 아님'],
  [/not a revision/, '수정 요청이 아님'],
  [/proposal offered/, '구성안을 먼저 제안함'],
  [/(?:^needs:)|missing facts/, '먼저 확인할 내용이 있음'],
  [/outline/, '구성을 작성하지 못함'],
  [/term not found/, '찾는 단어가 문서에 없음'],
  [/a deck/, '슬라이드에는 해당 없음'],
  [/^no .* (on|for|to) /, '이번 요청에는 해당 없음'],
]

const STATUS_REASON: Partial<Record<PipelineStage['status'], string>> = {
  skipped: '이번 요청에는 필요 없음',
  failed: '내부 오류로 실패',
  stopped: '이 단계에서 중단됨',
  waiting: '답변을 기다리는 중',
  cancelled: '중단됨',
}

export function stageReason(stage: PipelineStage): string {
  const raw = (stage.reason ?? '').trim()
  if (!raw) return STATUS_REASON[stage.status] ?? ''
  if (/[가-힣]/.test(raw)) return raw
  return REASONS.find(([pattern]) => pattern.test(raw))?.[1] ?? STATUS_REASON[stage.status] ?? ''
}
