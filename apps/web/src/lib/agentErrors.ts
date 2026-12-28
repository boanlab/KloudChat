import { ApiError } from '@/lib/api'

/** Where in the agent form a refusal points: the form opens that part and focuses it. */
export type AgentErrorPlace = 'name' | 'gap' | 'settings' | 'output' | 'tools' | 'advanced' | 'process'

/** Message and place for every agent-save refusal code; `tests/test_agent_save_errors.py` checks coverage. */
const AGENT_SAVE_ERRORS: Record<string, { message: string; place?: AgentErrorPlace }> = {
  slug_taken: { message: '이미 사용 중인 핸들입니다. 다른 핸들을 입력하세요.', place: 'name' },
  not_found: { message: '에이전트를 찾을 수 없습니다. 목록을 새로 고친 뒤 다시 여세요.' },
  agent_retired: { message: '더 이상 제공되지 않는 에이전트이므로 수정할 수 없습니다.' },
  duplicate_skill_ids: { message: '스킬과 도구 › 스킬에 같은 스킬이 중복되어 있습니다.', place: 'tools' },
  invalid_skill_ids: { message: '스킬과 도구 › 스킬에 사용할 수 없는 스킬이 있습니다. 다시 선택하세요.', place: 'tools' },
  active_skills_too_long: {
    message: '항상 적용할 스킬이 너무 깁니다(합계 최대 약 8,000토큰). 하나 이상을 「필요할 때」로 바꾸세요.',
    place: 'tools',
  },
  duplicate_tool_names: { message: '스킬과 도구 › 도구에 같은 도구가 중복되어 있습니다.', place: 'tools' },
  unknown_tools: { message: '스킬과 도구 › 도구에 현재 사용할 수 없는 도구가 있습니다. 제거한 뒤 저장하세요.', place: 'tools' },
  check_skill_unknown: { message: '검사 스킬을 찾을 수 없습니다. 「추가로 할 일」의 검사 항목을 확인하세요.', place: 'process' },
  design_system_not_found: { message: '이전 디자인 설정을 찾을 수 없습니다. 형식·디자인에서 디자인 지침을 입력하세요.', place: 'output' },
  design_template_not_found: { message: '이전 문서 설정을 찾을 수 없습니다. 형식·디자인에서 문서 형식을 선택하세요.', place: 'output' },
  design_template_surface_mismatch: {
    message: '문서 설정이 사용할 화면과 맞지 않습니다. 고급 › 사용할 화면에서 변경하세요.',
    place: 'output',
  },
  agent_surface_unknown: { message: '처음 여는 화면을 확인할 수 없습니다. 고급 › 처음 여는 화면에서 다시 선택하세요.', place: 'advanced' },
  agent_surface_not_in_kinds: { message: '처음 여는 화면이 사용할 화면에 포함되어 있지 않습니다. 고급 › 사용할 화면을 확인하세요.', place: 'advanced' },
  doc_format_unknown: { message: '문서 형식을 찾을 수 없습니다. 형식·디자인에서 다시 선택하세요.', place: 'output' },
  doc_format_needs_report: { message: '문서 형식은 보고서 화면에서만 사용할 수 있습니다. 고급 › 사용할 화면에서 보고서를 켜세요.', place: 'advanced' },
  gap_detector_unknown: { message: '빠진 정보 질문: 「자료에 답이 있는지 판단」 방법을 선택하세요.', place: 'gap' },
  gap_keywords_empty: { message: '빠진 정보 질문: 「다음 단어가 있으면 답변된 것으로 판단」에 단어를 하나 이상 입력하세요.', place: 'gap' },
  gap_pattern_unsafe: {
    message: '빠진 정보 질문: 패턴은 300자 이내로 입력하고 반복 횟수를 {0,10}처럼 제한하세요. 반복 안에 다른 반복을 넣을 수 없습니다.',
    place: 'gap',
  },
  gap_too_many: { message: '빠진 정보 질문은 12개까지 추가할 수 있습니다.', place: 'gap' },
  gap_id_invalid: { message: '빠진 정보 질문의 번호가 중복되었습니다. 해당 질문을 삭제하고 다시 추가하세요.', place: 'gap' },
  gap_question_empty: { message: '빠진 정보 질문: 「질문 내용」을 입력하세요.', place: 'gap' },
  process_sections: { message: '세부 설정: 목차는 12개까지 입력할 수 있습니다.', place: 'settings' },
  process_table: { message: '세부 설정: 필수 표는 3개까지 추가할 수 있습니다. 표마다 열 이름을 2~8개 입력하세요.', place: 'settings' },
  process_summary: { message: '세부 설정: 핵심 요약 줄 수는 1~4 사이로 입력하세요.', place: 'settings' },
  process_style: { message: '세부 설정: 문체는 개조식만 선택할 수 있습니다.', place: 'settings' },
  process_pages: { message: '세부 설정: 페이지 수 제한은 1~30 사이로 입력하세요.', place: 'settings' },
  process_prepass: { message: '세부 설정: 작성 전 계산은 목록에서 5개까지 선택할 수 있습니다.', place: 'settings' },
  process_date_base: { message: '세부 설정: 날짜 기준은 자료에 적힌 날짜 또는 회의 날짜 중에서 선택하세요.', place: 'settings' },
  process_stage: { message: '세부 설정: 값 맞추기에 알 수 없는 항목이 있습니다. 다시 선택하세요.', place: 'settings' },
  process_check: { message: '세부 설정: 계산 확인에 알 수 없는 항목이 있습니다. 다시 선택하세요.', place: 'settings' },
  process_judged: { message: '세부 설정: 판정 검사에 알 수 없는 항목이 있습니다. 다시 선택하세요.', place: 'settings' },
  process_amend: { message: '세부 설정: 빠진 것 채우기에 알 수 없는 항목이 있습니다. 다시 선택하세요.', place: 'settings' },
  process_head: { message: '세부 설정: 머리 채우기에 알 수 없는 항목이 있습니다. 다시 선택하세요.', place: 'settings' },
  process_rules: { message: '세부 설정: 검토 규칙은 8개까지 입력할 수 있습니다.', place: 'settings' },
  process_draws: { message: '세부 설정: 이미지 설정을 선택하세요.', place: 'settings' },
  process_outline: { message: '세부 설정: 고정 목차를 사용하려면 목차를 입력하세요.', place: 'settings' },
  process_mode_unknown: { message: '진행 과정을 다시 선택하세요.', place: 'process' },
  process_invalid: { message: '진행 과정을 불러오지 못했습니다. 진행 과정을 다시 선택하세요.', place: 'process' },
  pipeline_not_found: { message: '가져오려던 순서를 찾을 수 없습니다. 진행 과정에서 다시 선택하세요.', place: 'process' },
  base_fixed: { message: '기본 제공 에이전트의 기본 과정은 바꿀 수 없습니다.', place: 'process' },
  base_unknown: { message: '선택할 수 없는 기본 과정입니다. 진행 과정에서 다시 선택하세요.', place: 'process' },
  base_required: { message: '진행 과정에서 기본 과정을 선택하세요.', place: 'process' },
  custom_not_offered: { message: '이 기본 과정은 단계를 직접 구성할 수 없습니다. 기본 과정 그대로 사용하세요.', place: 'process' },
  bound_surface: {
    message: '마지막 단계의 출력 형식이 에이전트 설정과 다릅니다. 진행 과정의 「이 에이전트가 만드는 것」을 확인하세요.',
    place: 'process',
  },
  invalid_pipeline: { message: '진행 과정의 단계를 확인하세요. 문제가 있는 단계에 이유가 표시되어 있습니다.', place: 'process' },
}

const CODE = /^([a-z][a-z0-9_]*)(?::.*)?$/
const HANGUL = /[가-힣]/

/** A failed agent save's sentence and place; never a machine code. */
export function agentSaveError(err: unknown, fallback: string): { message: string; place?: AgentErrorPlace } {
  if (!(err instanceof ApiError)) return { message: fallback }
  const code = CODE.exec(err.detail ?? '')?.[1] ?? ''
  const known = code ? AGENT_SAVE_ERRORS[code] : undefined
  if (known) return known
  if (err.status < 500 && HANGUL.test(err.detail ?? '')) return { message: err.detail }
  return { message: fallback }
}
