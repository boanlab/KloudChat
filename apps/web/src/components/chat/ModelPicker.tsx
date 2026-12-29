import { phoneModelParts } from '@/lib/phoneModel'
import type { Translator } from '@/lib/useT'
import {
  Check,
  ChevronDown,
  Cpu,
  Eye,
  Gauge,
  Save,
  Shield,
  ShieldCheck,
  TriangleAlert,
  WandSparkles,
  Wrench,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { sessionView, selfHosted } from '@/lib/localOnly'
import { errorCode, errorMessage } from '@/lib/api'
import { refusalSentence } from '@/lib/failures'
import { Badge, Dropdown, useMenuClose } from '@/components/ui'
import { InfoButton, InfoPanel, useInfoPanel } from '@/components/ui/InfoPanel'
import { hasRunDetail, modelRows, runChip } from '@/lib/runInfo'
import { cn, formatTokens } from '@/lib/utils'
import { effectiveModelId, startingRoutingMode, useStore } from '@/store/useStore'
import type { ModelInfo, RoutingMode, SessionKind } from '@/types'
import { useT } from '@/lib/useT'
import { isSuperEntry, isSuperMode, superLaneTitle } from '@/lib/superAgent'

/** Price label in the modality's own unit; text models quote both directions. */
function rateLabel(m: ModelInfo, t: Translator): string {
  if (m.modality === 'image') return t.n('{n} 크레딧 / 장', m.creditPerImage ?? m.creditCost)
  // Priced by tokens (not per call): quoted like a text model.
  if (m.modality === 'audio' && m.creditPerCall) return t.n('{n} 크레딧 / 회', m.creditPerCall)
  if (m.creditCost === 0 && m.inputCreditCost === 0) {
    return t('무료')
  }
  return t('1,000토큰당 입력 {in} · 출력 {out} 크레딧')
    .replace('{in}', m.inputCreditCost.toLocaleString())
    .replace('{out}', m.creditCost.toLocaleString())
}

/** Row count from which the search box is shown. */
const SEARCHABLE_FROM = 8

/** Data-boundary label and tone for a model. */
function boundary(
  m: ModelInfo, t: (s: string) => string,
): { text: string; tone: string; hint: string } | null {
  if (m.strictLocal) {
    return { text: t('내부 전용'), tone: 'text-success', hint: t('질문과 자료가 조직 외부로 전송되지 않습니다.') }
  }
  if (m.dataBoundary === 'self_hosted') {
    return { text: t('내부 · 외부 전송 미확인'), tone: 'text-warn', hint: t('우리 조직에서 운영하지만 외부 전송 여부가 확인되지 않은 모델입니다.') }
  }
  // hybrid, external and unknown share a tone: the server ranks them together.
  if (m.dataBoundary === 'hybrid') {
    return { text: t('외부 전환 가능'), tone: 'text-warn', hint: t('이용량이 많을 때는 외부 서비스(OpenRouter)의 같은 모델로 전환될 수 있습니다. 내부 전용 대화에서는 전환되지 않습니다.') }
  }
  if (m.dataBoundary === 'external') return { text: t('외부 제공'), tone: 'text-warn', hint: t('외부 업체가 운영하는 모델입니다.') }
  if (m.dataBoundary === 'unknown') return { text: t('처리 위치 미확인'), tone: 'text-warn', hint: t('데이터 처리 위치가 확인되지 않은 모델입니다.') }
  return null
}

/** A model row with its ⓘ: the row selects, the ⓘ only opens the run details beneath it. */
function ModelRow({ m, children }: { m: ModelInfo; children: ReactNode }) {
  const t = useT()
  const panel = useInfoPanel()
  const detail = hasRunDetail(m)
  return (
    <div ref={panel.wrap} className="relative" data-testid="model-row">
      <div className="flex items-start">
        {children}
        {detail && (
          <InfoButton
            panel={panel}
            label={t('{name} 실행 정보').replace('{name}', m.name || m.label)}
            className="mt-1 mr-0.5"
            testId="model-info-button"
          />
        )}
      </div>
      <InfoPanel
        panel={panel}
        rows={detail ? modelRows(m, t) : []}
        className="mx-2.5 mb-1.5"
        testId="model-info-panel"
      />
    </div>
  )
}

type Lane = {
  mode: RoutingMode
  title: string
  available: boolean
  blurb: string
  /** Super Agent: a typical answer's credits; `''` hides the line. */
  cost?: string
}

function superReason(reason: string | null, t: (s: string) => string): string {
  return reason === 'no_models'
    ? t('이 계정에서 사용할 수 있는 모델이 없습니다.')
    : t('모델 목록을 불러오는 중입니다.')
}

/** 「답변당 보통 0~120 크레딧」; free when every class runs on a self-hosted model. */
function superEstimate(
  estimate: { min: number; max: number } | null,
  t: (s: string) => string,
): string {
  if (!estimate) return ''
  if (estimate.max === 0) return t('답변당 보통 무료')
  return t('답변당 보통 {min}~{max} 크레딧')
    .replace('{min}', estimate.min.toLocaleString())
    .replace('{max}', estimate.max.toLocaleString())
}

export function ModelPicker({
  kind,
  sessionId,
  variant = 'toolbar',
  label,
  projectId,
  onEnableAuto,
  onBusyChange,
  homePick = false,
  onStartWithModel,
  describedBy,
}: {
  kind: SessionKind
  /** When set, the picker reads and writes this session's model. */
  sessionId?: string | null
  /** `field` styles the trigger as a form control (settings). */
  variant?: 'toolbar' | 'field'
  /** Accessible name prefix for the field variant. */
  label?: string
  /** The project a new conversation would start in (its strict-local rule shows before sending). */
  projectId?: string | null
  /** Enables Auto routing; on `/new/chat` the composer creates the session first. */
  onEnableAuto?: (mode: RoutingMode) => void | Promise<void>
  /** Reports an in-flight selection so a turn does not race it. */
  onBusyChange?: (busy: boolean) => void
  /** Home-screen composer: on picture/av surfaces a pick also sets the person's start; on chat, report and slides it stays with the conversation. */
  homePick?: boolean
  /** Starts the conversation on a picked model (chat, report, slides before one exists). */
  onStartWithModel?: (modelId: string) => void | Promise<void>
  /** Id of a line that says why the conversation starts where it does. */
  describedBy?: string
}) {
  const t = useT()
  const field = variant === 'field'
  const [selectionPending, setSelectionPending] = useState(false)
  const {
    models,
    modelByKind,
    agents,
    setModel,
    setSessionModel,
    setSessionRoutingMode,
    setSessionLocalOnly,
    pickSuperEntry,
    sessions,
    modelsLoading,
    litellmAvailable,
    autoRouting,
    superAgent,
    defaultRouting,
    user,
    setNotice,
  } = useStore()
  const session = sessionId ? sessions.find((s) => s.id === sessionId) : undefined
  // a local-only conversation's `local/` models are strict-local (`lib/localOnly`)
  // (an outside model is not offered there: the server would keep the turn inside anyway)
  const usable = models.filter(
    (m) => m.kinds.includes(kind) && (!session?.localOnly || selfHosted(m)),
  ).map((m) => sessionView(m, session))
  // what `usable[0]` becomes once the conversation is local-only
  const localDefault = models.find(
    (m) => m.kinds.includes(kind) && selfHosted(m),
  )?.id

  const currentId = effectiveModelId(session, kind, agents, modelByKind)
  const current = usable.find((m) => m.id === currentId)
  const active = current ?? usable[0]
  // A picture or av surface without the admin's default: none chosen, said so (never the first or cheapest).
  const noDefault = !current && (kind === 'image' || kind === 'av')
  const routedSurface = kind === 'chat' || kind === 'report' || kind === 'slides' || kind === 'sheet'
  // the switch shows where a conversation can keep to self-hosted models
  const localOnlyOffer = Boolean(sessionId) && !field && routedSurface &&
    usable.some((m) => selfHosted(m))
  // Outside a conversation (the home screen, the personal default), the mode a new one would start in.
  const startingMode = !session && !sessionId && routedSurface
    ? startingRoutingMode({ superAgent, user, defaultRouting, agents }, kind, null, projectId)
    : undefined
  // The personal default (설정 › 환경설정) offers both Super Agent entries like any model.
  const fieldLanes: RoutingMode[] | undefined = field && !routedSurface ? [] : undefined
  const laneMode = session?.routingMode ?? startingMode
  const superLane = routedSurface && isSuperMode(laneMode) ? laneMode : undefined
  const autoLane = superLane ?? (kind === 'chat' && session?.routingMode !== 'manual'
    ? session?.routingMode
    : undefined)
  const legacyAutoActive = autoLane === 'auto' || autoLane === 'auto_quality'
  const autoActive = legacyAutoActive || superLane !== undefined
  const unresolvedAgentModel = !autoActive &&
    (kind === 'chat' || kind === 'report' || kind === 'slides' || kind === 'sheet') &&
    Boolean(session?.agentId && !session.model && !agents.some((agent) => agent.id === session.agentId))
  // Auto needs a session or a caller that creates one; the server settles a document's lane after the strict-local rule.
  const canRouteAuto = (kind === 'chat' || kind === 'report' || kind === 'slides' || kind === 'sheet') &&
    (Boolean(sessionId) || Boolean(onEnableAuto) || field)
  // What this conversation would start on, and what the saved personal default is: a pick in a
  // conversation is that conversation's only, so 「기본값으로 저장」 is how it becomes the default.
  const choice = superLane ?? (legacyAutoActive || unresolvedAgentModel || noDefault ? undefined : current?.id)
  const adminStart = (defaultRouting as Partial<Record<SessionKind, RoutingMode>> | undefined)?.[kind] ?? 'super'
  const savedStart = user?.preferences.modelByKind?.[kind] ??
    (adminStart === 'manual' ? modelByKind[kind] : adminStart)
  const offerSaveDefault = !field && routedSurface && Boolean(user) && !session?.agentId &&
    Boolean(choice) && choice !== savedStart
  const persistSelection = async (action: () => void | Promise<void>) => {
    if (selectionPending) return
    setSelectionPending(true)
    onBusyChange?.(true)
    try {
      await action()
    } catch (err) {
      // a refused change (e.g. `local_only_locked`) is said, not left as an unhandled rejection
      setNotice(refusalSentence(errorCode(err), t) ?? errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setSelectionPending(false)
      onBusyChange?.(false)
    }
  }

  if (!active) {
    return (
      <span
        className={cn(
          'flex items-center gap-1.5 text-base text-faint',
          field ? 'h-9 w-full rounded-control border border-line bg-panel px-3' : 'px-2 py-1.5',
        )}
      >
        <Cpu size={14} />
        {modelsLoading ? t('모델 불러오는 중…') : t('사용 가능한 모델 없음')}
      </span>
    )
  }
  const modelLabel = unresolvedAgentModel
    ? t('에이전트 기본 모델')
    : noDefault
      ? t('기본 모델 없음 · 모델 선택')
      : active.label
  const triggerText = superLane
    ? t(superLaneTitle(superLane))
    : legacyAutoActive
      ? `${autoLane === 'auto_quality' ? t('Auto · 품질 우선') : t('Auto · 비용 절약')} · ${modelLabel}`
      : modelLabel

  return (
    <Dropdown
      align={field ? 'left' : 'right'}
      matchTrigger={field}
      className={
        field
          ? 'min-w-0'
          : 'w-[calc(100vw-2rem)] max-w-[340px] min-w-0 sm:w-auto sm:min-w-[340px]'
      }
      trigger={({ open }) => (
        <button
          type="button"
          disabled={selectionPending}
          aria-busy={selectionPending}
          // The full name, also where a phone shows the short one.
          aria-label={label ? `${label}: ${superLane ? t(superLaneTitle(superLane)) : modelLabel}` : triggerText}
          aria-describedby={describedBy}
          title={!field ? triggerText : undefined}
          className={cn(
            'flex h-9 items-center gap-1.5 rounded-control text-base font-medium transition-colors',
            field
              ? cn(
                  'w-full justify-between border bg-panel px-3',
                  open ? 'border-accent' : 'border-line hover:border-line-strong',
                )
              : cn(
                  'min-w-0 px-2.5',
                  open ? 'bg-elevated text-fg' : 'text-muted hover:bg-elevated hover:text-fg',
                ),
          )}
        >
          <span className="flex min-w-0 items-center gap-1.5">
            {autoActive ? <Gauge size={14} /> : <Cpu size={14} />}
            <span className={cn('truncate', !field && 'max-w-[220px] phone:hidden')}>{triggerText}</span>
            {!field && (
              // A phone keeps what tells models apart; the menu has the full name.
              <span className="hidden min-w-[120px] items-baseline gap-1 phone:flex" data-testid="model-phone-label">
                {superLane || unresolvedAgentModel || noDefault ? (
                  <span className="truncate">{superLane ? t(superLaneTitle(superLane)) : modelLabel}</span>
                ) : (
                  (() => {
                    const { core, place } = phoneModelParts(active, t)
                    return (
                      <>
                        {autoActive && <span className="shrink-0">Auto ·</span>}
                        {/* The name gives way at its end; where it runs stays. */}
                        <span className="min-w-0 truncate">{core}</span>
                        {place && <span className="shrink-0 text-faint">· {place}</span>}
                      </>
                    )
                  })()
                )}
              </span>
            )}
          </span>
          <ChevronDown size={14} className="shrink-0 text-faint" />
        </button>
      )}
    >
      <ModelMenu
        usable={usable}
        active={active}
        unresolvedAgentModel={unresolvedAgentModel || noDefault}
        autoLane={autoLane}
        autoRouting={autoRouting}
        superAgent={superAgent}
        showAuto={canRouteAuto}
        onlyLanes={fieldLanes}
        litellmAvailable={litellmAvailable}
        selectionPending={selectionPending}
        localOnly={localOnlyOffer ? {
          on: Boolean(session?.localOnly),
          // off only before the first turn: earlier turns were never masked
          locked: Boolean(session?.localOnly) && (session?.messageCount ?? 0) > 0,
          toggle: (on: boolean) => persistSelection(async () => {
            await setSessionLocalOnly(sessionId!, on)
            // an outside model would be refused inside: move to the local default the picker shows
            if (on && localDefault && !autoActive && currentId && currentId !== localDefault &&
              !selfHosted(models.find((m) => m.id === currentId))) {
              await setSessionModel(sessionId!, localDefault)
            }
          }),
        } : undefined}
        onSaveDefault={offerSaveDefault && choice ? () => {
          if (isSuperEntry(choice)) pickSuperEntry(kind, choice)
          else setModel(kind, choice)
        } : undefined}
        onAuto={(mode) => {
          return persistSelection(() => {
            if (field) return isSuperMode(mode) ? pickSuperEntry(kind, mode) : undefined
            if (onEnableAuto) return onEnableAuto(mode)
            if (sessionId) return setSessionRoutingMode(sessionId, mode)
          })
        }}
        onPick={(id) => {
          // Keyed off `sessionId`, not the session row: the list can lag behind the URL.
          return persistSelection(() => {
            if (field) return setModel(kind, id)
            // Chat/report/slides picks belong to the conversation; the saved default is unchanged
            if (routedSurface) {
              if (sessionId) return setSessionModel(sessionId, id)
              if (onStartWithModel) return onStartWithModel(id)
              return
            }
            // the home screen's unsent picture or av conversation: the pick is also this surface's start
            if (homePick) setModel(kind, id)
            if (sessionId) return setSessionModel(sessionId, id)
            if (!homePick) setModel(kind, id)
          })
        }}
      />
    </Dropdown>
  )
}

/** Menu body; split out so it can call `useMenuClose` inside the Dropdown context. */
function ModelMenu({
  usable,
  active,
  unresolvedAgentModel,
  autoLane,
  autoRouting,
  superAgent,
  showAuto,
  onlyLanes,
  litellmAvailable,
  selectionPending,
  onAuto,
  onPick,
  onSaveDefault,
  localOnly,
}: {
  usable: ModelInfo[]
  active: ModelInfo
  unresolvedAgentModel: boolean
  autoLane: RoutingMode | undefined
  autoRouting: ReturnType<typeof useStore.getState>['autoRouting']
  superAgent: ReturnType<typeof useStore.getState>['superAgent']
  showAuto: boolean
  /** Only these Super Agent entries (the personal default offers the installation's start). */
  onlyLanes?: RoutingMode[]
  litellmAvailable: boolean
  selectionPending: boolean
  onAuto: (mode: RoutingMode) => void | Promise<void>
  onPick: (id: string) => void | Promise<void>
  /** Saves the current choice as the surface's personal default; absent when it already is. */
  onSaveDefault?: () => void
  /** The conversation's 「내부 전용」 switch; absent where it does not apply. */
  localOnly?: { on: boolean; locked: boolean; toggle: (on: boolean) => void | Promise<void> }
}) {
  const t = useT()
  const closeMenu = useMenuClose()
  const [query, setQuery] = useState('')
  const needle = query.trim().toLowerCase()
  const shown = needle
    ? usable.filter((m) => `${m.label} ${m.id}`.toLowerCase().includes(needle))
    : usable
  // Vendor groups in catalogue order.
  const groups = [...shown.reduce((map, m) => {
    const vendor = m.vendor || m.provider
    map.set(vendor, [...(map.get(vendor) ?? []), m])
    return map
  }, new Map<string, ModelInfo[]>())]
  const autoReason =
    autoRouting.reason === 'classifier_unavailable'
      ? t('내부 분류 모델을 사용할 수 없습니다.')
      : autoRouting.reason === 'no_economy_models'
        ? t('사용할 수 있는 절약 모델이 없습니다.')
        : t('관리자가 Auto 비용 절약을 켜지 않았습니다.')
  const qualityReason =
    autoRouting.qualityReason === 'classifier_unavailable'
      ? t('내부 분류 모델을 사용할 수 없습니다.')
      : autoRouting.qualityReason === 'no_quality_models'
        ? t('관리자가 사용할 상위 모델을 지정하지 않았습니다.')
        : t('관리자가 Auto 품질 우선을 켜지 않았습니다.')
  const superLanes: Lane[] = [
    {
      mode: 'super',
      title: superLaneTitle('super'),
      available: superAgent.default.available,
      blurb: superAgent.default.available
        ? t('질문에 맞는 모델과 추론 강도를 자동으로 선택합니다.')
        : superReason(superAgent.default.reason, t),
      cost: superEstimate(superAgent.default.estimate, t),
    },
    {
      mode: 'super_strict',
      title: t(superLaneTitle('super_strict')),
      available: superAgent.strict.available,
      blurb: superAgent.strict.available
        ? t('내부 모델 중에서만 선택합니다. 질문과 자료가 외부로 전송되지 않습니다.')
        : superReason(superAgent.strict.reason, t),
      cost: superEstimate(superAgent.strict.estimate, t),
    },
  ]
  const lanes: Lane[] = [
    {
      mode: 'auto',
      title: t('Auto · 비용 절약'),
      available: autoRouting.available,
      blurb: autoRouting.available
        ? t('간단한 질문에는 절약 모델을 사용합니다.')
        : autoReason,
    },
    {
      mode: 'auto_quality',
      title: t('Auto · 품질 우선'),
      available: autoRouting.qualityAvailable,
      blurb: autoRouting.qualityAvailable
        ? t('복잡한 요청에만 상위 모델을 사용합니다. 데이터 전송 범위는 현재 모델보다 넓어지지 않습니다.')
        : qualityReason,
    },
  ]
  // Super Agent replaces the Auto lanes; one shows only while selected
  const offeredLanes = showAuto
    ? [
        ...superLanes.filter((lane) =>
          (lane.available || autoLane === lane.mode) && (!onlyLanes || onlyLanes.includes(lane.mode))),
        ...lanes.filter((lane) => autoLane === lane.mode),
      ]
    : []
  return (
    <>
      {offeredLanes.length > 0 && (
        <div className="border-b border-line p-1.5" role="group" aria-label={t('Auto')}>
          {offeredLanes.map((lane) => (
            <button
              key={lane.mode}
              type="button"
              role="menuitemradio"
              aria-checked={autoLane === lane.mode}
              disabled={!lane.available || selectionPending}
              onClick={() => {
                void onAuto(lane.mode)
                closeMenu()
              }}
              className="flex w-full items-start gap-2.5 rounded-control px-2.5 py-2 text-left transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-55"
            >
              <span className="mt-0.5 w-4 shrink-0 text-accent">
                {autoLane === lane.mode ? <Check size={14} /> : <Gauge size={14} />}
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-1.5">
                  <span className="text-base font-semibold">{lane.title}</span>
                  <Badge tone={lane.available ? 'success' : 'neutral'}>
                    {lane.available ? t('사용 가능') : t('사용 불가')}
                  </Badge>
                </span>
                <span className="mt-0.5 block text-sm text-muted">{lane.blurb}</span>
                {lane.cost !== undefined ? (
                  lane.cost && (
                    <span className="mt-1 block truncate text-xs text-faint">{lane.cost}</span>
                  )
                ) : (
                  <span className="mt-1 block truncate text-xs text-faint">
                    {lane.mode === 'auto_quality' ? t('현재 모델') : t('품질 모델')}: {unresolvedAgentModel ? t('에이전트 기본 모델') : active.label}
                  </span>
                )}
              </span>
            </button>
          ))}
        </div>
      )}
      <div className="px-2.5 pt-2 pb-1 text-xs font-semibold tracking-wide text-faint uppercase">
        {offeredLanes.length > 0 ? t('모델 직접 선택') : t('모델')}
      </div>
      {usable.length > SEARCHABLE_FROM && (
        <div className="px-1.5 pb-1">
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t('모델 검색')}
            aria-label={t('모델 검색')}
            autoComplete="off"
            className="h-8 w-full rounded-control border border-line bg-panel px-2.5 text-sm text-fg outline-none placeholder:text-faint focus:border-accent"
            // Typing must not walk the menu's focus; Escape still closes it.
            onKeyDown={(e) => {
              if (e.key !== 'Escape') e.stopPropagation()
            }}
          />
          {needle && shown.length === 0 && (
            <p className="px-1 pt-1.5 text-sm text-faint">{t('일치하는 모델이 없습니다.')}</p>
          )}
        </div>
      )}
      {!litellmAvailable && (
        <div className="mx-1.5 mb-1 flex items-start gap-2 rounded-control border border-warn/30 bg-warn/5 px-2.5 py-2 text-sm text-warn">
          <TriangleAlert size={13} className="mt-0.5 shrink-0" />
          <span>
            {t('모델 목록을 모두 불러오지 못했습니다. 지금은 일부 모델만 선택할 수 있습니다.')}
          </span>
        </div>
      )}
      {groups.map(([vendor, rows]) => (
        <div key={vendor}>
          {groups.length > 1 && (
            <div className="px-2.5 pt-2 pb-0.5 text-2xs font-semibold tracking-wide text-faint uppercase">
              {vendor}
            </div>
          )}
          {rows.map((m) => {
            const boundaryOf = boundary(m, t)
            const free = m.creditCost === 0 && m.inputCreditCost === 0
            const chip = runChip(m, t)
            return (
        <ModelRow key={m.id} m={m}>
        <button
          type="button"
          role="menuitemradio"
          aria-checked={!unresolvedAgentModel && !isSuperMode(autoLane) && m.id === active.id}
          onClick={() => {
            void onPick(m.id)
            closeMenu()
          }}
          disabled={selectionPending}
          className="flex min-w-0 flex-1 items-start gap-2.5 rounded-control px-2.5 py-2 text-left transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-55"
        >
          <span className="mt-0.5 w-4 shrink-0 text-accent">
            {!unresolvedAgentModel && !isSuperMode(autoLane) && m.id === active.id && <Check size={14} />}
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1.5">
              {/* Under a vendor heading the row shows the bare name; `label` includes the vendor. */}
              <span className="truncate text-base font-medium">
                {groups.length > 1 ? m.name : m.label}
              </span>
            </span>
            {/* Wraps between items on a phone; only a long price wraps inside itself. */}
            <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-faint">
              <span className="flex min-w-0 flex-wrap items-center gap-x-1">
                {boundaryOf && (
                  <span className={cn('flex items-center gap-1 whitespace-nowrap', boundaryOf.tone)} title={boundaryOf.hint}>
                    {m.strictLocal && <ShieldCheck size={11} />}
                    {boundaryOf.text}
                  </span>
                )}
                {boundaryOf && <span aria-hidden>·</span>}
                <span className={cn(free && 'text-free')}>{rateLabel(m, t)}</span>
              </span>
              {m.contextWindow && (
                <span className="whitespace-nowrap">{formatTokens(m.contextWindow)} ctx</span>
              )}
              {chip && (
                <span className="whitespace-nowrap rounded-control border border-line px-1 text-2xs" data-testid="model-run-chip">
                  {chip}
                </span>
              )}
              {m.supportsVision && <Eye size={11} />}
              {m.supportsTools && <Wrench size={11} />}
              {m.modality === 'image' && m.editsImages && (
                <span className="flex items-center gap-0.5 whitespace-nowrap" data-testid="model-edits-images" title={t('이미지를 수정할 수 있는 모델입니다.')}>
                  <WandSparkles size={11} />
                  {t('이미지 수정 가능')}
                </span>
              )}
            </span>
          </span>
        </button>
        </ModelRow>
            )
          })}
        </div>
      ))}
      {localOnly && (
        <div className="mt-1 border-t border-line p-1.5">
          <button
            type="button"
            role="menuitemcheckbox"
            aria-checked={localOnly.on}
            disabled={selectionPending || localOnly.locked}
            title={localOnly.locked ? t('대화를 시작한 뒤에는 내부 전용을 끌 수 없습니다. 외부 모델을 사용하려면 새 대화를 시작하세요.') : undefined}
            onClick={() => void localOnly.toggle(!localOnly.on)}
            className="flex w-full items-start gap-2.5 rounded-control px-2.5 py-2 text-left transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-55"
          >
            <span className="mt-0.5 w-4 shrink-0 text-success">
              {localOnly.on ? <ShieldCheck size={14} /> : <Shield size={14} />}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-base font-medium">
                {localOnly.on ? t('내부 전용 켜짐') : t('내부 전용 대화')}
              </span>
              <span className="mt-0.5 block text-sm text-muted">
                {t('내부 모델만 사용하며, 외부 모델로 전환되지 않습니다.')}
              </span>
            </span>
          </button>
        </div>
      )}
      {onSaveDefault && (
        <div className="mt-1 border-t border-line p-1.5">
          <button
            type="button"
            role="menuitem"
            disabled={selectionPending}
            onClick={() => {
              onSaveDefault()
              closeMenu()
            }}
            className="flex w-full items-start gap-2.5 rounded-control px-2.5 py-2 text-left transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-55"
          >
            <span className="mt-0.5 w-4 shrink-0 text-accent">
              <Save size={14} />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-base font-medium">{t('기본값으로 저장')}</span>
              <span className="mt-0.5 block text-sm text-muted">
                {t('새 대화를 현재 선택한 모델로 시작합니다.')}
              </span>
            </span>
          </button>
        </div>
      )}
    </>
  )
}
