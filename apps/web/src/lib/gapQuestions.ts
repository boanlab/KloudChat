import type { GapQuestion } from '@/types'

/** A field of a question that must be filled before saving, and what to say about it. */
export type GapProblem = { field: 'question' | 'words' | 'name' | 'pattern'; message: string }

/** Unbounded repeats the server refuses (`gap_questions.regex_ok`): `*`, `+`, `{n,}`. */
const UNBOUNDED = /(?<!\\)[*+]|\{\d{1,4},\}/

/** What each question still needs, by id; empty when it can be saved. */
export function gapProblems(rows: GapQuestion[]): Record<string, GapProblem> {
  const out: Record<string, GapProblem> = {}
  for (const q of rows) {
    const d = q.detector
    if (!q.question.trim()) out[q.id] = { field: 'question', message: '「질문 내용」을 입력하세요.' }
    else if (d.type === 'keyword' && !(d.words ?? []).some((w) => w.trim()))
      out[q.id] = { field: 'words', message: '자료에 답이 있는지 판단할 단어를 하나 이상 입력하세요. 쉼표로 구분합니다.' }
    else if (d.type === 'builtin' && !d.name) out[q.id] = { field: 'name', message: '찾을 항목을 선택하세요.' }
    else if (d.type === 'regex' && (!(d.pattern ?? '').trim() || UNBOUNDED.test(d.pattern ?? '')))
      out[q.id] = {
        field: 'pattern',
        message: (d.pattern ?? '').trim() ? '반복은 {0,10}처럼 횟수를 지정하세요. *와 +는 사용할 수 없습니다.' : '패턴을 입력하세요.',
      }
  }
  return out
}

/** The id of a question's field, for focusing it from a save that stopped on it. */
export const gapFieldId = (id: string, field: GapProblem['field']) => `gap-${id}-${field}`
