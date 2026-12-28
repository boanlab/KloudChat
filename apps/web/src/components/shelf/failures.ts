/** Why a guide could not be made, in words. */
export function shelfFailure(code: string | undefined, t: (s: string) => string): string {
  switch (code) {
    case 'no_strict_local_model':
      return t('내부 자료를 처리할 수 있는 모델이 없습니다. 관리자에게 문의하세요.')
    case 'internal_data_requires_strict_local':
      return t('내부 자료에는 내부 모델만 사용할 수 있습니다.')
    case 'insufficient_credits':
      return t('크레딧이 부족합니다.')
    case 'no_sources':
    case 'nothing_to_read':
      return t('읽을 수 있는 자료가 없습니다.')
    case 'governance_unavailable':
      return t('관리 정책을 확인할 수 없어 중단했습니다. 잠시 뒤 다시 시도하세요.')
    default:
      return t('만들지 못했습니다. 잠시 뒤 다시 시도하세요.')
  }
}
