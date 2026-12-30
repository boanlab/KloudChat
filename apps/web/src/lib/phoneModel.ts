import type { ModelInfo } from '@/types'

/** Phone chip: the name without a trailing parenthesis, then where it runs (「Qwen3.8 27B」, 「내부」). */
export function phoneModelParts(m: Pick<ModelInfo, 'name' | 'label' | 'strictLocal' | 'dataBoundary'>, t: (s: string) => string): { core: string; place: string } {
  const core = (m.name || m.label).replace(/\s*\([^)]*\)\s*$/, '').trim()
  const place = m.strictLocal
    ? t('내부 전용')
    : m.dataBoundary === 'self_hosted' || m.dataBoundary === 'hybrid'
      ? t('내부')
      : m.dataBoundary === 'external'
        ? t('외부')
        : ''
  return { core, place }
}
