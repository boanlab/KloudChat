import { Gauge, RotateCcw, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Button, Card, Field, Select } from '@/components/ui'
import { errorCode, errorMessage, type SuperAgentRule } from '@/lib/api'
import {
  SUPER_CLASSES,
  SUPER_CLASS_LABEL,
  SUPER_EFFORT_LABEL,
  SUPER_OVERRIDE_ROWS,
} from '@/lib/superAgent'
import { useStore } from '@/store/useStore'
import { localOnlyView, selfHosted } from '@/lib/localOnly'
import { useT } from '@/lib/useT'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { useUnsavedMark } from '@/lib/unsaved'
import { tokenRate } from '@/lib/utils'
import type { ModelInfo, SuperAgentClass } from '@/types'

/** Super Agent policy refusal codes. */
const SUPER_REFUSALS: Record<string, string> = {
  super_agent_class_unknown: '표에 알 수 없는 작업 종류가 있습니다.',
  super_agent_effort_invalid: '추론 강도 값이 올바르지 않습니다.',
  super_agent_model_invalid: '표에 현재 제공되지 않거나 해당 작업에 사용할 수 없는 모델이 있습니다.',
  super_agent_strict_model_must_be_strict_local: '내부 전용 열에는 내부 모델만 선택할 수 있습니다.',
  adaptive_classifier_must_be_zero_cost_strict_local: '분류 모델로는 무료 내부 모델만 선택할 수 있습니다.',
}

const EFFORTS = Object.keys(SUPER_EFFORT_LABEL) as SuperAgentRule['effort'][]

/** Super Agent's classifier and the class → model table (설정 › 시스템 › 라우팅); no switch. */
export function SuperAgentSection() {
  const t = useT()
  const phone = useMediaQuery('(max-width: 40rem)')
  const { governance, loadGovernance, saveGovernance, models, loadModels, superAgent } = useStore()
  const [classifierModelId, setClassifierModelId] = useState('')
  const [rules, setRules] = useState<Record<string, SuperAgentRule>>({})
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const dirty = useRef(false)
  const markUnsaved = useUnsavedMark('system.superagent')
  const touched = () => {
    dirty.current = true
    markUnsaved(true)
    setSaved(false)
    setError(null)
  }

  useEffect(() => {
    void loadGovernance()
  }, [loadGovernance])

  useEffect(() => {
    if (!governance || dirty.current) return
    setClassifierModelId(governance.adaptiveClassifierModelId ?? '')
    setRules(governance.superAgentRules ?? {})
  }, [governance])

  const defaults = governance?.superAgentDefaultRules ?? {}
  const chatModels = models.filter((model) => model.kinds.includes('chat'))
  const documentModels = models.filter((model) => model.kinds.includes('report'))
  // every `local/` model, as a strict turn sees it: a twinned one never goes to its twin there
  const strictOnly = (pool: ModelInfo[]) => pool.filter(selfHosted).map(localOnlyView)
  const classifiers = strictOnly(chatModels).filter(
    (model) => model.inputCreditCost === 0 && model.creditCost === 0,
  )
  const setRule = (name: SuperAgentClass, patch: Partial<SuperAgentRule>) => {
    setRules((current) => ({ ...current, [name]: { ...current[name], ...patch } }))
    touched()
  }
  const options = (pool: ModelInfo[], current: string, keepsClass = false, strictColumn = false) => (
    <>
      {keepsClass && <option value="">{t('작업 종류별 모델 사용')}</option>}
      {current && !pool.some((model) => model.id === current) && (
        <option value={current}>
          {current} · {t('현재 사용 불가')}
        </option>
      )}
      {/* The name whole in the box; the price is the line under it (and the option's title). */}
      {pool.map((model) => (
        <option key={model.id} value={model.id} title={`${model.label} · ${tokenRate(model, t)}`}>
          {/* a phone card has less room: the name without the vendor, and in the strict-local
              column (its heading says so) without 「(strict-local)」 */}
          {phone
            ? strictColumn
              ? (model.name || model.label).replace(/\s*\(strict-local\)$/, '')
              : model.name || model.label
            : model.label}
        </option>
      ))}
    </>
  )
  /** The chosen model's price under its select; nothing for 「그대로」 or an unserved model. */
  const rate = (pool: ModelInfo[], id: string) => {
    const model = pool.find((m) => m.id === id)
    return model ? <p className="mt-0.5 truncate text-xs text-faint" data-testid="model-rate">{tokenRate(model, t)}</p> : null
  }

  return (
    <Card className="space-y-4 p-4 max-sm:p-3">
      <div className="flex items-start gap-3">
        <div className="grid size-9 shrink-0 place-items-center rounded-control bg-accent-soft text-accent max-sm:hidden">
          <Gauge size={17} />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-base font-medium">Super Agent</p>
          <p className="text-sm text-muted">
            {t('질문 유형에 따라 아래 표의 모델과 추론 강도를 적용합니다. 개인정보나 내부 자료가 포함되면 내부 전용 열을 적용합니다.')}
          </p>
          <p className="text-sm text-muted">
            {t('제목, 메모리, 요약, 코드 작성 같은 보조 작업은 표의 「간단한 질문」과 「코드」에 지정한 내부 모델이 처리합니다.')}
          </p>
        </div>
      </div>

      <Field
        label={t('분류 모델')}
        hint={t('규칙만으로 유형을 판단하기 어려운 질문에 사용합니다. 무료 내부 모델만 선택할 수 있습니다.')}
      >
        <Select
          value={classifierModelId}
          onChange={(event) => {
            setClassifierModelId(event.target.value)
            touched()
          }}
        >
          <option value="">{t('표의 「간단한 질문」 내부 전용 모델')}</option>
          {options(classifiers, classifierModelId)}
        </Select>
      </Field>

      {/* A phone stacks each row as a card with its own field names; wider screens keep the table. */}
      <div className="overflow-x-auto max-sm:overflow-visible">
        <table className="w-full min-w-[760px] text-sm max-sm:block max-sm:min-w-0" data-testid="super-agent-table">
          <caption className="sr-only">{t('작업 종류별 모델')}</caption>
          <thead className="max-sm:hidden">
            <tr className="text-left text-xs text-faint">
              <th scope="col" className="py-1.5 pr-2 font-medium">{t('작업 종류')}</th>
              <th scope="col" className="py-1.5 pr-2 font-medium">Super Agent</th>
              <th scope="col" className="py-1.5 pr-2 font-medium">{t('Super Agent (내부 전용)')}</th>
              <th scope="col" className="py-1.5 pr-2 font-medium">{t('추론 강도')}</th>
              <th scope="col" className="py-1.5 font-medium">{t('추론 강도 (내부 전용)')}</th>
            </tr>
          </thead>
          <tbody className="max-sm:block max-sm:space-y-2">
            {SUPER_CLASSES.map((name) => {
              const rule = rules[name] ?? defaults[name]
              if (!rule) return null
              const pool = name === 'document' || name === 'complex_document' || name.startsWith('document_') ? documentModels : chatModels
              const label = t(SUPER_CLASS_LABEL[name])
              return (
                <tr
                  key={name}
                  className="border-t border-line align-top max-sm:block max-sm:space-y-2 max-sm:rounded-control max-sm:border max-sm:p-3"
                >
                  <th scope="row" className="py-2 pr-2 text-left font-medium max-sm:block max-sm:p-0">{label}</th>
                  <td className="py-2 pr-2 max-sm:block max-sm:p-0">
                    <span className="mb-1 hidden text-xs text-faint max-sm:block" aria-hidden>Super Agent</span>
                    <Select
                      aria-label={t('{class} · Super Agent 모델').replace('{class}', label)}
                      value={rule.model}
                      onChange={(event) => setRule(name, { model: event.target.value })}
                    >
                      {options(pool, rule.model, SUPER_OVERRIDE_ROWS.has(name))}
                    </Select>
                    {rate(pool, rule.model)}
                  </td>
                  <td className="py-2 pr-2 max-sm:block max-sm:p-0">
                    <span className="mb-1 hidden text-xs text-faint max-sm:block" aria-hidden>{t('Super Agent (내부 전용)')}</span>
                    <Select
                      aria-label={t('{class} · 내부 전용 모델').replace('{class}', label)}
                      value={rule.strictModel}
                      onChange={(event) => setRule(name, { strictModel: event.target.value })}
                    >
                      {options(strictOnly(pool), rule.strictModel, SUPER_OVERRIDE_ROWS.has(name), true)}
                    </Select>
                    {rate(strictOnly(pool), rule.strictModel)}
                  </td>
                  <td className="py-2 pr-2 max-sm:block max-sm:p-0">
                    <span className="mb-1 hidden text-xs text-faint max-sm:block" aria-hidden>{t('추론 강도')}</span>
                    {/* As wide as its longest label: a shared column width cut 「추론 높음」. */}
                    <Select
                      className="min-w-[10.5em]"
                      aria-label={t('{class} · 추론 강도').replace('{class}', label)}
                      value={rule.effort}
                      onChange={(event) =>
                        setRule(name, { effort: event.target.value as SuperAgentRule['effort'] })}
                    >
                      {EFFORTS.map((effort) => (
                        <option key={effort} value={effort}>{t(SUPER_EFFORT_LABEL[effort])}</option>
                      ))}
                    </Select>
                  </td>
                  <td className="py-2 max-sm:block max-sm:p-0">
                    <span className="mb-1 hidden text-xs text-faint max-sm:block" aria-hidden>{t('추론 강도 (내부 전용)')}</span>
                    <Select
                      className="min-w-[10.5em]"
                      aria-label={t('{class} · 내부 전용 추론 강도').replace('{class}', label)}
                      value={rule.strictEffort ?? rule.effort}
                      onChange={(event) =>
                        setRule(name, { strictEffort: event.target.value as SuperAgentRule['effort'] })}
                    >
                      {EFFORTS.map((effort) => (
                        <option key={effort} value={effort}>{t(SUPER_EFFORT_LABEL[effort])}</option>
                      ))}
                    </Select>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-faint">
        {t('다시 요청하거나 더 자세한 답변을 요청할 때, 또는 빈 답변이 나온 뒤에는 「재요청 또는 빈 답변 이후」에 지정한 모델이 답변합니다.')}
      </p>
      <p className="text-xs text-faint">
        {t('대시보드, 차트, 그래프를 그리는 코드와 아티팩트는 「대시보드·차트」에 지정한 모델이 작성합니다.')}
      </p>
      <p className="text-xs text-faint">
        {t('보고서와 슬라이드는 「보고서·슬라이드」에 지정한 모델이 작성합니다. 개요, 어려운 부분, 수정 작업은 그 아래 항목에 지정한 모델이 처리하며, 비워 두면 작성 모델이 함께 처리합니다.')}
      </p>
      <p className="text-xs text-faint">
        {t('양식을 따르거나 자료가 많은 문서는 「복잡한 문서」에 지정한 모델이 작성합니다. 응답하지 못하면 「보고서·슬라이드」에 지정한 모델로 전환합니다.')}
      </p>
      <p className="text-xs text-faint">
        {t('파일을 사용하는 질문에는 「내부 자료 작업」에 지정한 모델이 답변합니다. 응답하지 못하면 내부 전용 기본 모델로 전환합니다.')}
      </p>

      {classifiers.length === 0 && (
        <p className="flex items-start gap-2 rounded-control border border-warn/30 bg-warn/5 px-3 py-2 text-sm text-warn">
          <TriangleAlert size={14} className="mt-0.5 shrink-0" />
          {t('무료 내부 분류 모델이 없어, 유형을 판단하기 어려운 질문에는 기본 규칙을 적용합니다.')}
        </p>
      )}
      {error && (
        <p role="alert" className="rounded-control border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">
          {error}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
        <Button
          variant="primary"
          disabled={busy}
          onClick={async () => {
            setBusy(true)
            setSaved(false)
            setError(null)
            try {
              await saveGovernance({
                superAgentRules: rules,
                ...(classifierModelId !== (governance?.adaptiveClassifierModelId ?? '')
                  ? { adaptiveClassifierModelId: classifierModelId || null }
                  : {}),
              })
              dirty.current = false
              markUnsaved(false)
              await loadModels()
              setSaved(true)
            } catch (saveError) {
              const reason = SUPER_REFUSALS[errorCode(saveError)]
              setError(
                reason ? t(reason) : errorMessage(saveError, t('Super Agent 설정을 저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')),
              )
            } finally {
              setBusy(false)
            }
          }}
        >
          {busy ? t('저장 중…') : t('Super Agent 설정 저장')}
        </Button>
        <Button
          variant="ghost"
          disabled={busy}
          onClick={() => {
            setRules(defaults)
            touched()
          }}
        >
          <RotateCcw size={14} />
          {t('표를 기본값으로')}
        </Button>
        {saved && <span className="text-sm text-success">{t('저장했습니다.')}</span>}
        {!saved && !superAgent.pending && !superAgent.default.available && (
          <span className="text-sm text-warn">
            {t('표에 지정한 모델 중 현재 사용할 수 있는 모델이 없어 Super Agent를 제공할 수 없습니다.')}
          </span>
        )}
      </div>
    </Card>
  )
}
