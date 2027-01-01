import { ArrowDown, ArrowUp, GripVertical, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Badge, Button, Card, ConfirmDialog, Input, Select, Switch } from '@/components/ui'
import { useStore } from '@/store/useStore'
import { localOnlyView, selfHosted } from '@/lib/localOnly'
import { useT } from '@/lib/useT'
import { cn } from '@/lib/utils'
import type { ModelInfo, SearchConsentMode } from '@/types'

const SEARCH_MODE_HELP: Record<SearchConsentMode, string> = {
  ask: '외부로 전송할 검색어를 보여 주고 확인을 요청합니다. 자료 내용은 전송하지 않습니다.',
  allow: '확인을 요청하지 않고 검색어만 외부로 전송합니다. 자료 내용은 전송하지 않습니다.',
  off: '내부 전용 대화에서는 웹을 검색하지 않습니다.',
}

/** Ordered strict-local safe model list (arrows or drag); ids missing from the admin's catalogue stay at the end. */
function SafeModelPriority({
  models,
  selected,
  onChange,
}: {
  models: ModelInfo[]
  selected: string[]
  onChange: (ids: string[]) => void
}) {
  const t = useT()
  const byId = new Map(models.map((m) => [m.id, m]))
  const ordered = selected.filter((id) => byId.has(id))
  const hidden = selected.filter((id) => !byId.has(id))
  const rest = models.filter((m) => !selected.includes(m.id))
  const [dragged, setDragged] = useState<string | null>(null)
  const [over, setOver] = useState<string | null>(null)
  const [said, setSaid] = useState('')
  const listRef = useRef<HTMLOListElement>(null)

  const save = (ids: string[]) => onChange([...ids, ...hidden])
  const move = (id: string, to: number, focus = false) => {
    const from = ordered.indexOf(id)
    if (from < 0 || to < 0 || to >= ordered.length || from === to) return
    const next = [...ordered]
    next.splice(from, 1)
    next.splice(to, 0, id)
    save(next)
    setSaid(
      t('{name} · {n}번째')
        .replace('{name}', byId.get(id)?.label ?? id)
        .replace('{n}', String(to + 1)),
    )
    // The pressed button may move away; keep keyboard focus on the row
    if (focus) {
      window.requestAnimationFrame(() =>
        listRef.current
          ?.querySelector<HTMLButtonElement>(`[data-model="${CSS.escape(id)}"] [data-move="${to > from ? 'down' : 'up'}"]:not(:disabled)`)
          ?.focus(),
      )
    }
  }

  return (
    <div className="border-t border-line pt-3">
      <p className="text-base font-medium">{t('개인정보 보호용 내부 모델')}</p>
      <p className="text-sm text-muted">
        {t('선택한 모델을 내부에서 사용할 수 없으면 이 목록의 첫 번째 모델로 전환합니다. 개인정보 확인 창에는 여기서 선택한 모델만 표시됩니다.')}
      </p>
      <p className="mt-0.5 text-xs text-faint">
        {t('내부 모델만 선택할 수 있습니다. 끌어서 순서를 바꿉니다.')}
      </p>
      <p className="sr-only" role="status" aria-live="polite">
        {said}
      </p>
      {ordered.length > 0 && (
        <ol ref={listRef} className="mt-2 space-y-1.5" aria-label={t('우선순위')} data-testid="safe-model-order">
          {ordered.map((id, i) => {
            const model = byId.get(id)!
            return (
              <li
                key={id}
                data-model={id}
                className={cn(
                  'flex items-center gap-2 rounded-control border border-line bg-panel px-2 py-1.5 text-base',
                  dragged === id && 'opacity-50',
                  over === id && dragged !== id && 'border-accent',
                )}
              >
                {/* Pointer drag (mouse, pen and touch alike): the row under the finger is where it lands. */}
                <span
                  aria-hidden
                  data-drag-handle
                  className="-my-1 grid size-8 shrink-0 cursor-grab touch-none place-items-center text-faint active:cursor-grabbing"
                  onPointerDown={(e) => {
                    e.preventDefault()
                    try {
                      e.currentTarget.setPointerCapture(e.pointerId)
                    } catch {
                      // Pointer no longer tracked by the browser
                    }
                    setDragged(id)
                    setOver(id)
                  }}
                  onPointerMove={(e) => {
                    if (dragged !== id) return
                    const rows = [...(listRef.current?.querySelectorAll<HTMLElement>('[data-model]') ?? [])]
                    const hit = rows.find((row) => {
                      const box = row.getBoundingClientRect()
                      return e.clientY >= box.top && e.clientY <= box.bottom
                    })
                    if (hit?.dataset.model) setOver(hit.dataset.model)
                  }}
                  onPointerUp={() => {
                    if (dragged === id && over && over !== id) move(id, ordered.indexOf(over))
                    setDragged(null)
                    setOver(null)
                  }}
                  onPointerCancel={() => {
                    setDragged(null)
                    setOver(null)
                  }}
                >
                  <GripVertical size={14} />
                </span>
                <span className="grid size-5 shrink-0 place-items-center rounded-full bg-elevated text-xs font-semibold tabular-nums">
                  {i + 1}
                </span>
                <label className="flex min-w-0 flex-1 items-center gap-2">
                  <input type="checkbox" checked onChange={() => save(ordered.filter((x) => x !== id))} />
                  <span className="min-w-0 flex-1 truncate">{model.label}</span>
                </label>
                {model.privacyOnly && <Badge tone="accent">{t('개인정보 전용')}</Badge>}
                <Button
                  variant="ghost"
                  size="icon"
                  data-move="up"
                  disabled={i === 0}
                  aria-label={t('{name} 위로 옮기기').replace('{name}', model.label)}
                  title={i === 0 ? t('이미 첫 번째입니다') : t('위로')}
                  onClick={() => move(id, i - 1, true)}
                >
                  <ArrowUp size={14} />
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  data-move="down"
                  disabled={i === ordered.length - 1}
                  aria-label={t('{name} 아래로 옮기기').replace('{name}', model.label)}
                  title={i === ordered.length - 1 ? t('이미 마지막입니다') : t('아래로')}
                  onClick={() => move(id, i + 1, true)}
                >
                  <ArrowDown size={14} />
                </Button>
              </li>
            )
          })}
        </ol>
      )}
      <div className="mt-1.5 space-y-1.5">
        {rest.map((model) => (
          <label
            key={model.id}
            className="flex items-center gap-2 rounded-control border border-dashed border-line px-3 py-2 text-base text-muted"
          >
            <input type="checkbox" checked={false} onChange={() => save([...ordered, model.id])} />
            <span className="min-w-0 flex-1 truncate">{model.label}</span>
            {model.privacyOnly && <Badge tone="accent">{t('개인정보 전용')}</Badge>}
          </label>
        ))}
        {models.length === 0 && (
          <p className="rounded-control border border-warn/30 bg-warn/5 px-3 py-2 text-sm text-warn">
            {t('사용할 수 있는 내부 모델이 없습니다. 사용자는 개인정보를 가리거나 내용을 수정하는 방법만 선택할 수 있습니다.')}
          </p>
        )}
      </div>
    </div>
  )
}


/** 시스템 설정 › 보안: what conversations may send out, and how long they are kept. */
export function SecuritySection() {
  const t = useT()
  const { governance, loadGovernance, setGovernance, models } = useStore()
  const [category, setCategory] = useState('')
  /** The retention field while it differs from what is saved; a number of days, or null when not one. */
  const [retention, setRetention] = useState<string | null>(null)
  const [shortening, setShortening] = useState<number | null>(null)
  const retentionDays = retention !== null && /^\d{1,5}$/.test(retention.trim()) ? Number(retention) : null
  const [shorteningAudit, setShorteningAudit] = useState<number | null>(null)
  const [swept, setSwept] = useState<number | null>(null)

  useEffect(() => {
    void loadGovernance()
  }, [loadGovernance])

  const auditYears = governance?.auditRetentionYears ?? 0

  const apply = async (patch: Partial<NonNullable<typeof governance>>) => {
    const cleared = await setGovernance(patch)
    // Shortening retention deletes stored bodies; report the count.
    if (cleared > 0) setSwept(cleared)
  }

  // every `local/` chat model, as a strict turn sees it (`models.strict_choices`)
  const strictModels = models
    .filter((model) => selfHosted(model) && model.kinds.includes('chat'))
    .map(localOnlyView)

  return (
    <div className="space-y-3">
    {!governance ? (
      <Card className="p-10 text-center text-base text-muted">{t('불러오는 중…')}</Card>
    ) : (
      <>
        <Card className="flex items-start gap-3 p-4">
          <div className="min-w-0 flex-1">
            <p className="text-base font-medium">{t('개인정보 마스킹')}</p>
            <p className="text-base text-muted">
              {t('외부로 전송될 수 있는 모델에 보내기 전에 주민등록번호, 카드번호, 전화번호, 이메일을 가리고, 가려진 상태로 저장합니다. 내부 모델로만 처리하는 요청은 가리지 않습니다.')}
            </p>
          </div>
          <Switch
            checked={governance.piiMasking}
            onChange={(v) =>
              void apply({
                piiMasking: v,
                ...(v ? { allowUserRawExternal: false } : {}),
              })
            }
            label={t('개인정보 마스킹')}
          />
        </Card>

        <Card className="space-y-4 p-4">
          <div className="flex items-start gap-3">
            <div className="min-w-0 flex-1">
              <p className="text-base font-medium">{t('외부 모델 개인정보 보호')}</p>
              <p className="text-base text-muted">
                {t('개인정보가 있으면 모델 전환, 마스킹, 편집 중 하나를 선택하도록 안내합니다.')}
              </p>
            </div>
            <Switch
              checked={governance.externalDataGuard}
              onChange={(value) => void apply({ externalDataGuard: value })}
              label={t('외부 모델 개인정보 보호')}
            />
          </div>

          <div className="flex items-start gap-3 border-t border-line pt-3">
            <div className="min-w-0 flex-1">
              <p className="text-base font-medium">{t('내부 자료는 내부 모델로만 처리')}</p>
              <p className="text-base text-muted">
                {t(
                  '첨부 파일, 프로젝트 파일, 메모리가 포함된 요청은 내부 모델로 처리합니다. 이후 그 대화에서는 외부 모델을 사용하지 않습니다.',
                )}
              </p>
            </div>
            <Switch
              checked={governance.internalDataStrictLocal}
              onChange={(value) => void apply({ internalDataStrictLocal: value })}
              label={t('내부 자료는 내부 모델로만 처리')}
            />
          </div>

          <div className="flex flex-wrap items-start gap-3 border-t border-line pt-3">
            <div className="min-w-0 flex-1 basis-64">
              <p className="text-base font-medium">{t('내부 전용 대화의 웹 검색')}</p>
              <p className="text-sm text-muted">
                {t(SEARCH_MODE_HELP[governance.strictLocalWebSearch ?? 'ask'])}
              </p>
            </div>
            <Select
              aria-label={t('내부 전용 대화의 웹 검색')}
              value={governance.strictLocalWebSearch ?? 'ask'}
              onChange={(e) => void apply({ strictLocalWebSearch: e.target.value as SearchConsentMode })}
              className="w-full sm:w-56"
            >
              <option value="ask">{t('매번 확인 (기본)')}</option>
              <option value="allow">{t('항상 허용(검색어만)')}</option>
              <option value="off">{t('사용 안 함')}</option>
            </Select>
          </div>

          <SafeModelPriority
            models={strictModels}
            selected={governance.privacySafeModelIds}
            onChange={(ids) => void apply({ privacySafeModelIds: ids })}
          />

          <div className="flex items-start gap-3 border-t border-line pt-3">
            <div className="min-w-0 flex-1">
              <p className="text-base font-medium">{t('원문 외부 전송 허용')}</p>
              <p className="text-sm text-muted">
                {t('사용자가 경고를 확인한 뒤 원문을 전송할 수 있도록 허용합니다. 개인정보 마스킹을 사용 중이면 항상 금지됩니다.')}
              </p>
            </div>
            <Switch
              checked={governance.allowUserRawExternal && !governance.piiMasking}
              disabled={governance.piiMasking}
              onChange={(value) => void apply({ allowUserRawExternal: value })}
              label={t('원문 외부 전송 허용')}
            />
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-start gap-3">
            <div className="min-w-0 flex-1">
              <p className="text-base font-medium">{t('차단 단어 필터')}</p>
              <p className="text-base text-muted">
                {t('아래 단어가 들어 있는 요청은 모델로 보내지 않고 거절합니다. 띄어쓰기는 구분하지 않으며, 같은 뜻의 다른 표현은 걸러내지 못합니다.')}
              </p>
            </div>
            <Switch
              checked={governance.intentFilter}
              onChange={(v) => void apply({ intentFilter: v })}
              label={t('차단 단어 필터')}
            />
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {governance.blockedCategories.map((c) => (
              <Badge key={c}>
                {c}
                <button
                  aria-label={t('{name} 제거').replace('{name}', c)}
                  className="ml-0.5 text-faint hover:text-fg"
                  onClick={() =>
                    void apply({
                      blockedCategories: governance.blockedCategories.filter((x) => x !== c),
                    })
                  }
                >
                  <X size={11} />
                </button>
              </Badge>
            ))}
            {governance.blockedCategories.length === 0 && (
              <span className="text-sm text-faint">{t('차단할 단어가 없어 필터가 적용되지 않습니다')}</span>
            )}
          </div>
          <div className="mt-2 flex gap-2">
            <Input
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              placeholder={t('예: 시험 부정행위')}
              aria-label={t('차단할 단어')}
              className="max-w-xs"
              onKeyDown={(e) => {
                if (e.key !== 'Enter' || !category.trim()) return
                void apply({
                  blockedCategories: [...governance.blockedCategories, category.trim()],
                })
                setCategory('')
              }}
            />
            <Button
              disabled={!category.trim()}
              title={!category.trim() ? t('추가할 단어를 입력하세요') : undefined}
              onClick={() => {
                void apply({
                  blockedCategories: [...governance.blockedCategories, category.trim()],
                })
                setCategory('')
              }}
            >
              {t('추가')}
            </Button>
          </div>
        </Card>

        <Card className="p-4">
          <p className="text-base font-medium">{t('유휴 자동 로그아웃')}</p>
          <p className="text-base text-muted">
            {t('설정한 시간 동안 활동이 없으면 자동으로 로그아웃합니다. 0으로 설정하면 사용하지 않습니다.')}
          </p>
          <div className="mt-2 flex items-center gap-2">
            <Input
              type="number"
              min={0}
              max={1440}
              key={governance.idleTimeoutMinutes}
              defaultValue={governance.idleTimeoutMinutes}
              aria-label={t('유휴 시간(분)')}
              className="max-w-28"
              onBlur={(e) => {
                // blank: no change (off is an explicit 0)
                const mins = e.target.value.trim()
                  ? Math.min(1440, Math.max(0, Math.round(Number(e.target.value)) || 0))
                  : governance.idleTimeoutMinutes
                e.target.value = String(mins)
                if (mins !== governance.idleTimeoutMinutes) {
                  void apply({ idleTimeoutMinutes: mins })
                }
              }}
            />
            <span className="text-base text-muted">{t('분')}</span>
          </div>
        </Card>

        <Card className="p-4">
          <p className="text-base font-medium">{t('대화 보관 기간')}</p>
          <p className="text-base text-muted">
            {t('설정한 일수가 지난 대화 내용을 삭제합니다. 사용 기록과 감사 로그는 유지됩니다. 0으로 설정하면 계속 보관합니다.')}
          </p>
          <div className="mt-2 flex items-center gap-2">
            <Input
              type="number"
              min={0}
              value={retention ?? String(governance.retentionDays)}
              onChange={(e) => setRetention(e.target.value)}
              aria-label={t('보관 기간(일)')}
              className="max-w-28"
            />
            <span className="text-base text-muted">{t('일')}</span>
            <Button
              disabled={retentionDays === null || retentionDays === governance.retentionDays}
              onClick={() => {
                if (retentionDays === null) return
                // a shorter time deletes at once; a longer one, or 0, deletes nothing
                if (retentionDays > 0 && (governance.retentionDays === 0 || retentionDays < governance.retentionDays)) {
                  setShortening(retentionDays)
                } else {
                  void apply({ retentionDays }).then(() => setRetention(null))
                }
              }}
            >
              {t('저장')}
            </Button>
          </div>
          {swept !== null && (
            <p className="mt-2 text-base text-warn">
              {t.n('보관 기간이 지난 메시지 {n}건의 내용을 삭제했습니다.', swept)}
            </p>
          )}
          <ConfirmDialog
            open={shortening !== null}
            onClose={() => setShortening(null)}
            onConfirm={() => {
              if (shortening !== null) void apply({ retentionDays: shortening }).then(() => setRetention(null))
            }}
            title={t('대화 보관 기간을 줄일까요?')}
            description={t.n('저장하는 즉시 모든 사용자의 대화에서 {n}일이 지난 내용이 삭제되며 되돌릴 수 없습니다.', shortening ?? 0)}
            confirmLabel={t('줄이고 삭제')}
          />
        </Card>

        <Card className="flex flex-wrap items-start gap-3 p-4">
          <div className="min-w-0 flex-1 basis-64">
            <p className="text-base font-medium">{t('감사 로그 보관 기간')}</p>
            <p className="text-base text-muted">{t('설정한 기간이 지난 감사 로그를 삭제합니다.')}</p>
          </div>
          <Select
            aria-label={t('감사 로그 보관 기간')}
            value={String(auditYears)}
            onChange={(e) => {
              const years = Number(e.target.value)
              if (years > 0 && (auditYears === 0 || years < auditYears)) setShorteningAudit(years)
              else void apply({ auditRetentionYears: years })
            }}
            className="w-full sm:w-56"
          >
            <option value="0">{t('계속 보관')}</option>
            {[...new Set([1, 2, 3, 5, 10, auditYears])].filter(Boolean).sort((a, b) => a - b).map((years) => (
              <option key={years} value={years}>{t.n('{n}년', years)}</option>
            ))}
          </Select>
          <ConfirmDialog
            open={shorteningAudit !== null}
            onClose={() => setShorteningAudit(null)}
            onConfirm={() => {
              if (shorteningAudit !== null) void apply({ auditRetentionYears: shorteningAudit })
            }}
            title={t('감사 로그 보관 기간을 줄일까요?')}
            description={t.n('저장하는 즉시 {n}년이 지난 감사 로그가 삭제되며 되돌릴 수 없습니다.', shorteningAudit ?? 0)}
            confirmLabel={t('줄이고 삭제')}
          />
        </Card>
      </>
    )}
    </div>
  )
}
