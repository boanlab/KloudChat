import { ApiError, errorCode, errorMessage, type StreamEvent } from '@/lib/api'
import { tooLargeMessage } from '@/lib/uploadLimit'
import type { Translator } from '@/lib/useT'

/** Sentences for API refusal codes and stream `error` events; an unknown code never reaches the screen. */
type T = Translator

const SKILLS = '선택한 스킬을 이 요청에 적용할 수 없습니다. 스킬을 변경한 뒤 다시 시도하세요.'

const REFUSALS: Record<string, string> = {
  skill_search_unavailable:
    '이 스킬에는 웹 검색이 필요하지만 지금은 검색을 사용할 수 없습니다. 조사할 자료를 붙여 넣거나 파일로 올리면 그 자료만으로 정리합니다.',
  session_busy: '아직 답변을 작성하고 있습니다. 답변이 끝나거나 중지한 뒤 다시 보내세요.',
  local_only_locked:
    '대화를 시작한 뒤에는 내부 전용을 끌 수 없습니다. 외부 모델을 사용하려면 새 대화를 시작하세요.',
  agent_disabled:
    '이 대화의 에이전트가 꺼져 있어 메시지를 보낼 수 없습니다. 에이전트 화면에서 다시 켜거나 다른 대화를 시작하세요.',
  agent_not_found: '이 대화의 에이전트를 더는 찾을 수 없습니다. 새 대화를 시작하세요.',
  agent_kind_mismatch: '이 화면에서는 이 에이전트를 사용할 수 없습니다.',
  agent_origin_gone:
    '이 에이전트는 원본의 지침으로 동작하는데, 원본이 삭제되었거나 공유가 해제되었습니다. 만든 사람에게 문의하거나 다른 에이전트를 사용하세요.',
  project_not_found: '이 대화의 프로젝트를 더는 찾을 수 없습니다.',
  session_not_found: '이 대화를 더는 찾을 수 없습니다.',
  attachment_not_found: '첨부 파일을 찾을 수 없습니다. 다시 첨부하세요.',
  skill_not_found: SKILLS,
  skill_not_installed: SKILLS,
  skill_kind_mismatch: SKILLS,
  too_many_skills: SKILLS,
  duplicate_skill_ids: SKILLS,
  skill_not_allowed_by_agent: '이 에이전트에서는 선택한 스킬을 사용할 수 없습니다. 스킬을 제외하거나 다른 에이전트를 선택하세요.',
  model_unavailable: '지금 이 화면에서는 이 모델을 사용할 수 없습니다. 모델을 바꿔 다시 시도하세요.',
  model_not_allowed: '내 계정에서 사용할 수 없는 모델입니다. 모델을 바꿔 다시 시도하세요.',
  no_models_available: '지금 사용할 수 있는 모델이 없습니다. 관리자에게 문의하세요.',
  default_image_model_unset:
    '이미지 기본 모델이 설정되지 않았습니다. 모델을 직접 선택하거나, 관리자에게 설정 › 모델에서 이미지 기본 모델을 지정하도록 요청하세요.',
  default_audio_model_unset:
    '오디오 기본 모델이 설정되지 않았습니다. 모델을 직접 선택하거나, 관리자에게 설정 › 모델에서 오디오 기본 모델을 지정하도록 요청하세요.',
  image_model_cannot_edit: '이 모델은 이미지를 수정할 수 없습니다. 다른 모델을 선택하세요.',
  image_edit_strict_local: '내부 자료가 포함된 이미지는 외부 모델로 수정할 수 없습니다.',
  image_source_not_found: '수정할 이미지를 찾을 수 없습니다.',
  image_source_unreadable: '수정할 이미지를 읽지 못했습니다. 다른 이미지로 다시 시도하세요.',
  internal_data_requires_strict_local:
    '내부 자료나 개인정보가 포함되어 내부 모델이 필요하지만, 사용할 수 있는 모델이 없습니다. 관리자에게 문의하세요.',
  factcheck_needs_web:
    '내부 자료나 개인정보가 포함된 문서는 웹 검색으로 사실을 확인할 수 없습니다. 확인할 내용이 외부 검색 엔진으로 전송되기 때문입니다.',
  freshness_verification_unavailable:
    '최신 정보를 확인할 수 없어 답변하지 않았습니다. 확인할 수 있는 자료를 제공하거나 웹 검색을 사용할 수 있는 환경에서 다시 시도하세요.',
  calculation_tool_unavailable:
    '현재 모델이나 에이전트에서는 계산 도구를 사용할 수 없습니다. 도구를 지원하는 모델이나 계산기가 허용된 에이전트로 변경한 뒤 다시 시도하세요.',
  strict_local_unavailable:
    '사용할 수 있는 내부 모델이 없어 답변하지 못했습니다. 잠시 뒤 다시 시도하세요.',
  document_personal_requires_internal: '이 문서에 개인정보가 있어 내부 모델로만 수정할 수 있습니다. 관리자에게 내부 모델 설정을 요청하세요.',
  voice_not_in_model: '선택한 음성을 이 모델에서 사용할 수 없습니다. 다른 음성을 선택하세요.',
  insufficient_credits: '이번 달 크레딧이 부족합니다.',
  no_credits: '이번 달 크레딧을 모두 사용했습니다.',
  surface_not_implemented: '아직 지원되지 않는 화면입니다.',
  agent_retired:
    '더 이상 제공되지 않는 에이전트여서 새 대화를 시작할 수 없습니다. 이전 대화는 계속 볼 수 있습니다. 다른 에이전트를 선택하세요.',
  retry_not_latest: '가장 최근 질문만 다시 시도할 수 있습니다. 대화 맨 아래에 있는 질문에서 다시 시도하세요.',
  retry_target_not_found: '다시 시도할 질문을 찾을 수 없습니다. 화면을 새로고침한 뒤 질문을 다시 보내세요.',
  search_consent_stale: '이미 처리된 검색 확인 요청입니다. 화면을 새로고침해 결과를 확인하세요.',
  session_id_taken: '대화를 시작하지 못했습니다. 화면을 새로고침한 뒤 새 대화를 시작하세요.',
  no_audio_models: '지금 사용할 수 있는 오디오 모델이 없습니다. 관리자에게 문의하세요.',
  diagram_failed: '도식을 그리지 못했습니다. 잠시 뒤 다시 시도하세요.',
  fork_chat_only: '이 지점부터 새 대화를 시작하는 기능은 일반 대화에서만 사용할 수 있습니다.',
  fork_target_not_found: '새 대화를 시작할 메시지를 찾을 수 없습니다. 화면을 새로고침한 뒤 다시 시도하세요.',
  fork_user_message_required: '내가 보낸 메시지에서만 새 대화를 시작할 수 있습니다. 내 질문을 선택하세요.',
  handoff_from_chat_only: '보고서나 슬라이드로 전환하는 기능은 일반 대화에서만 사용할 수 있습니다.',
  auto_is_not_a_model_id: '「자동」은 모델 이름이 아닙니다. 모델을 직접 선택하거나 자동 모드를 다시 선택하세요.',
  auto_routing_chat_only: '자동 모델 선택은 일반 대화에서만 사용할 수 있습니다. 모델을 직접 선택하세요.',
  governance_unavailable:
    '개인정보 검사를 실행할 수 없어 요청을 보내지 못했습니다. 잠시 뒤 다시 시도하세요.',
}

/** 503s answered before anything is written. */
const REFUSED_503 = new Set([
  'governance_unavailable', 'no_models_available', 'strict_local_unavailable', 'published_model_unavailable',
])

/**
 * Send refused before the turn was written: any 4xx, or a 503 the server names itself.
 * A bare 502-504 from a gateway is not this (the turn may be running).
 */
export function refusedBeforeWrite(error: unknown): error is ApiError {
  if (!(error instanceof ApiError)) return false
  return (error.status >= 400 && error.status < 500) || REFUSED_503.has(errorCode(error))
}

/** A refused picture, figure or document edit: our sentence for a known code, else `fallback`. */
export function mediaFailure(err: unknown, fallback: string, t: T): string {
  // A named code is ours to explain at any status (`diagram_failed` is a 502).
  const code = err instanceof ApiError ? errorCode(err) : ''
  return code && REFUSALS[code] ? t(REFUSALS[code]) : errorMessage(err, fallback)
}

/** A refused request, by its code. `undefined` when there is no code at all. */
export function refusalSentence(code: string, t: T): string | undefined {
  // `http_5xx` is no refusal: the server failed, and the caller's fallback says so.
  if (!code || /^http_5\d\d$/.test(code)) return undefined
  const known = REFUSALS[code]
  if (known) return t(known)
  if (code.startsWith('skill_tools_unavailable:')) {
    return t('선택한 스킬에 필요한 도구({tool})를 현재 모델이나 경로에서 사용할 수 없습니다. 스킬을 제외하거나 모델을 바꿔 다시 보내세요.').replace(
      '{tool}',
      code.slice('skill_tools_unavailable:'.length),
    )
  }
  if (code.startsWith('blocked_category:')) {
    return t('관리자 정책에 따라 요청이 차단되었습니다({code}).').replace(
      '{code}',
      code.slice('blocked_category:'.length),
    )
  }
  // A code nobody wrote a sentence for is no help to the reader; the plain sentence says what to do.
  return t('요청을 처리하지 못했습니다. 문제가 계속되면 관리자에게 문의하세요.')
}

/** Sentence for a stream that ended in an `error` event; the upstream `reason` is quoted after it. */
export function streamFailureSentence(
  event: Extract<StreamEvent, { type: 'error' }>,
  t: T,
  turn?: { keptInside?: boolean },
): string {
  const code = event.code ?? ''
  const status = /^upstream_(\d{3})$/.exec(code)?.[1]
  // KloudLLM's concurrency gate: the internal model is full, not LiteLLM's rate limit
  if (status === '429' && event.reason?.includes('local_saturated')) {
    return turn?.keptInside
      ? t('이용량이 많아 답변하지 못했습니다. 이 대화는 내부 모델만 사용합니다. 잠시 뒤 다시 시도하세요.')
      : t('이용량이 많아 답변하지 못했습니다. 잠시 뒤 다시 시도하세요.')
  }
  let sentence: string | undefined
  if (code === 'upstream_unreachable') {
    sentence = t(
      '모델 서버에 연결할 수 없습니다. 관리자가 「시스템 설정 › 프록시」에서 게이트웨이 주소와 상태를 확인해야 합니다.',
    )
  } else if (code === 'context_length_exceeded') {
    sentence = t(
      '대화가 너무 길어 이 모델이 처리할 수 없습니다. 첨부를 줄이거나, 더 긴 입력을 지원하는 모델을 선택하거나, 새 대화에서 이어 가세요.',
    )
  } else if (status === '401' || status === '403') {
    sentence = t('모델 서버가 인증을 거부했습니다. 관리자가 KloudLLM 앱 키를 확인해야 합니다.')
  } else if (status === '404') {
    sentence = t('모델 서버에서 이 모델을 찾을 수 없습니다. 모델을 바꿔 다시 시도하세요.')
  } else if (status === '429') {
    sentence = t('모델 서버의 요청 한도를 초과했습니다. 잠시 뒤 다시 시도하세요.')
  } else if (status?.startsWith('4')) {
    sentence = t('모델 서버가 요청을 거부했습니다.')
  } else if (status?.startsWith('5')) {
    sentence = t('모델 서버 오류로 답변을 받지 못했습니다. 잠시 뒤 다시 시도하세요.')
  }
  const text = sentence ?? t(event.message)
  return event.reason ? `${text} — ${event.reason}` : text
}

/** A refusal's sentence, with when to try again if the server said (`Retry-After`). */
export function withRetryWait(sentence: string, err: unknown, t: T): string {
  const wait = err instanceof ApiError ? err.retryAfter : undefined
  if (!wait) return sentence
  const when = wait < 120
    ? t.n('{n}초 뒤에 다시 보낼 수 있습니다.', wait)
    : t('{n}분 뒤에 다시 보낼 수 있습니다.').replace('{n}', String(Math.ceil(wait / 60)))
  return `${sentence} ${when}`
}

/** A conversation that could not be started from a card or a menu. */
export function startFailure(err: unknown, t: T): string {
  return refusalSentence(errorCode(err), t) ?? errorMessage(err, t('대화를 시작하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
}

/**
 * A file that did not go up, by why. Retry advice only where retrying can help:
 * a file that is too large or of a kind we cannot read fails the same way next time.
 */
export function uploadFailure(err: unknown, t: T): string {
  if (!(err instanceof ApiError)) {
    return t('연결이 끊겨 올리지 못했습니다. 인터넷 연결을 확인한 뒤 다시 올리세요.')
  }
  if (err.status === 401) return t('로그인이 만료되었습니다. 다시 로그인한 뒤 파일을 올리세요.')
  if (err.status === 408 || err.status === 0) {
    return t('연결이 끊겨 올리지 못했습니다. 인터넷 연결을 확인한 뒤 다시 올리세요.')
  }
  const code = errorCode(err)
  const tooLong = /^video_too_long_(\d+)min$/.exec(code)?.[1]
  if (tooLong) return t('영상이 너무 깁니다. {n}분 이하로 나눠 올리세요.').replace('{n}', tooLong)
  const limit = /^file_too_large_(\d+)mb$/.exec(code)?.[1]
  if (limit) return tooLargeMessage(Number(limit))
  if (err.status === 413) {
    // The API and our own check already name the limit in a sentence; a bare proxy 413 gets the configured one.
    return errorMessage(err, tooLargeMessage())
  }
  if (err.status === 415 || code === 'not_media') {
    return t('지원하지 않는 파일 형식입니다. 다른 형식으로 변환한 뒤 올리세요.')
  }
  if (err.status === 422) {
    return t('파일을 읽을 수 없습니다. 파일이 비어 있거나 손상되지 않았는지 확인하세요.')
  }
  if (err.status >= 500) {
    return t('서버 오류로 올리지 못했습니다. 잠시 뒤 다시 시도하세요.')
  }
  return refusalSentence(code, t) ?? errorMessage(err, t('올리지 못했습니다. 파일을 확인한 뒤 다시 올리세요.'))
}
