/** Work steps and pipeline runs of an answer. */
import { uid } from '@/lib/utils'
import type { Message, PipelineRun, PipelineStage, Step } from '@/types'
import { tr } from '@/store/state'

/** The UI's step categories; anything else is a tool call. */
const STEP_TYPES = new Set<Step['type']>(['thinking', 'tool', 'artifact', 'pipeline'])

/** The run a message streams: announced by a `run` event, filled stage by stage. */
export function runStarted(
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
export function withStage(m: Message, stage: PipelineStage): Message {
  const run: PipelineRun = m.run ?? { id: stage.runId ?? '', status: 'running', stages: [] }
  const at = run.stages.findIndex((x) => x.name === stage.name)
  const stages = at >= 0 ? run.stages.map((x, i) => (i === at ? stage : x)) : [...run.stages, stage]
  const status: PipelineRun['status'] =
    stage.status === 'waiting' ? 'waiting' : stage.status === 'failed' ? 'failed'
      : stage.status === 'stopped' ? 'stopped' : run.status
  return { ...m, run: { ...run, status, stages } }
}

/** A stored `routing.run`, when the message carries one. */
export function storedRun(routing: unknown): PipelineRun | undefined {
  const run = (routing as { run?: PipelineRun } | null)?.run
  return run && typeof run.id === 'string' && Array.isArray(run.stages) ? run : undefined
}

/** A live run is settled once its stream ends; what it was waiting on stays. */
export function settleRun(m: Message): Message {
  return m.run && m.run.status === 'running' ? { ...m, run: { ...m.run, status: 'done' } } : m
}

export function toStep(raw: Record<string, unknown>): Step {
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
  }
  // Stored labels are Korean; rebuilt here in the current language from the structured fields.
  return { ...step, ...retold(step) }
}

/** Names printed before a line switches to counting. */
const NAMES_SHOWN = 6

export function named(names: string[], more: '외 {n}건' | '외 {n}개'): string {
  const shown = names.slice(0, NAMES_SHOWN).join(' · ')
  return names.length > NAMES_SHOWN
    ? `${shown} ${tr(more).replace('{n}', String(names.length - NAMES_SHOWN))}`
    : shown
}

function retold(step: Step): Partial<Step> {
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

export function appliedSkillsStep(event: {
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

export function upsertStep(steps: Step[] | undefined, step: Step): Step[] {
  const current = steps ?? []
  return current.some((item) => item.id === step.id)
    ? current.map((item) => (item.id === step.id ? step : item))
    : [...current, step]
}
