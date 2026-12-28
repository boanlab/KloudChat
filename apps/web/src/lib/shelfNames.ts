/** User-facing 지식 서가 feature names; strings reference them via placeholders (`{studio}`). Server copy: `services/shelf_names.py`. */
export const SHELF_NAMES = {
  /** The feature as a whole (working name). */
  shelf: '지식 서가',
  sources: '자료',
  guide: '자료 안내',
  studio: '스튜디오',
  notes: '메모함',
} as const

export type StudioKind =
  | 'study_guide'
  | 'faq'
  | 'briefing'
  | 'timeline'
  | 'glossary'
  | 'mindmap'
  | 'quiz'
  | 'flashcards'

/** Studio outputs by kind: name and one-line description (Korean source strings). */
export const STUDIO_KINDS: Record<StudioKind, { name: string; about: string }> = {
  study_guide: { name: '학습 가이드', about: '핵심 개념과 복습 문제·답안을 한 문서로 정리' },
  faq: { name: 'FAQ', about: '자료로 답할 수 있는 질문과 답변' },
  briefing: { name: '브리핑 문서', about: '바쁜 사람을 위한 핵심 요점·근거·시사점' },
  timeline: { name: '타임라인', about: '자료 속 날짜가 있는 사건을 시간순으로 정리' },
  glossary: { name: '용어집', about: '자료에 나오는 용어와 뜻 정리' },
  mindmap: { name: '마인드맵', about: '주제의 구조를 도식 한 장으로 정리' },
  quiz: { name: '퀴즈', about: '객관식·단답형 문제, 해설과 출처 포함' },
  flashcards: { name: '플래시카드', about: '앞뒤로 넘기며 외우는 카드' },
}

export const DOCUMENT_KINDS: StudioKind[] = ['study_guide', 'faq', 'briefing', 'timeline', 'glossary', 'mindmap']
export const LEARNING_KINDS: StudioKind[] = ['quiz', 'flashcards']

/** Fills `{shelf}`, `{studio}`, `{notes}`, `{guide}`, `{sources}` with the translated names. */
export function withNames(text: string, t: (s: string) => string): string {
  return text
    .replace('{shelf}', t(SHELF_NAMES.shelf))
    .replace('{studio}', t(SHELF_NAMES.studio))
    .replace('{notes}', t(SHELF_NAMES.notes))
    .replace('{guide}', t(SHELF_NAMES.guide))
    .replace('{sources}', t(SHELF_NAMES.sources))
}
