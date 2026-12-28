import { Check, Loader2, Sparkles, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Dropdown, MenuLabel } from '@/components/ui'
import { artifactsApi, errorMessage } from '@/lib/api'
import { mediaFailure } from '@/lib/failures'
import { cn } from '@/lib/utils'
import { useStore } from '@/store/useStore'
import type { Artifact, Critique, LintFinding } from '@/types'
import { useT } from '@/lib/useT'

/** Findings by `where` (none → `''`), so each part is rewritten once. */
export function byWhere(findings: LintFinding[]): Map<string, LintFinding[]> {
  const groups = new Map<string, LintFinding[]>()
  for (const finding of findings) {
    const key = finding.where ?? ''
    const held = groups.get(key)
    if (held) held.push(finding)
    else groups.set(key, [finding])
  }
  return groups
}

/** One fix instruction naming a part's findings. */
export function fixNote(findings: LintFinding[], one: string, many: string): string {
  if (findings.length === 1) return one.replace('{message}', findings[0].message)
  return many.replace(
    '{list}',
    findings.map((f, i) => `${i + 1}. ${f.message}`).join('\n'),
  )
}

function Finding({ finding, onFix }: { finding: LintFinding; onFix?: () => Promise<void> }) {
  const t = useT()
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const [done, setDone] = useState(false)

  const fix = async () => {
    if (!onFix) return
    setBusy(true)
    setFailed(null)
    try {
      await onFix()
      setDone(true)
    } catch (err) {
      setFailed(errorMessage(err, t('수정하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="group flex gap-2 rounded-control px-1.5 py-1.5 text-sm hover:bg-elevated">
      <span
        className={cn(
          'mt-0.5 h-fit shrink-0 rounded-full px-1.5 py-0.5 text-xs font-medium',
          finding.severity === 'P0' ? 'bg-warn/10 text-warn' : 'bg-elevated text-faint',
        )}
      >
        {finding.severity}
      </span>
      <span className="min-w-0 flex-1">
        {finding.where && <span className="block text-xs text-faint">{finding.where}</span>}
        {finding.message}
        {failed && <span className="mt-0.5 block text-xs text-danger">{failed}</span>}
      </span>
      {onFix &&
        (done ? (
          <Check size={13} className="mt-1 shrink-0 text-success" />
        ) : (
          <button
            type="button"
            onClick={() => void fix()}
            disabled={busy}
            className={cn(
              'mt-0.5 h-fit shrink-0 rounded-control px-1.5 py-0.5 text-xs transition-opacity',
              busy
                ? 'text-faint opacity-100'
                : 'text-muted opacity-0 hover:text-fg focus-visible:opacity-100 group-hover:opacity-100',
            )}
          >
            {busy ? <Loader2 size={13} className="animate-spin" /> : t('문제 수정')}
          </button>
        ))}
    </li>
  )
}

/** Lint findings and on-demand model review; badge counts P0 when any. */
export function LintFindings({
  findings,
  artifact,
  onFix,
  onFixAll,
}: {
  findings?: LintFinding[]
  /** Enables the model review; omitted: lint only. */
  artifact?: Artifact
  /** Sends one finding to the revision path; omitted where none. */
  onFix?: (finding: LintFinding) => Promise<void>
  /** Fixes all, one instruction per part. */
  onFixAll?: (findings: LintFinding[]) => Promise<void>
}) {
  const t = useT()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [fixingAll, setFixingAll] = useState(false)
  const [fixAllError, setFixAllError] = useState<string | null>(null)
  const [fixedAll, setFixedAll] = useState(false)
  const loadArtifacts = useStore((s) => s.loadArtifacts)

  const lint = findings ?? []
  const critique: Critique | undefined = artifact?.critique
  const all = [...lint, ...(critique?.findings ?? [])]
  const reviewable = Boolean(artifact)
  if (all.length === 0 && !reviewable) return null

  const wrong = all.filter((f) => f.severity === 'P0')
  const fixAll = async () => {
    if (!onFixAll) return
    setFixingAll(true)
    setFixAllError(null)
    try {
      await onFixAll(all)
      setFixedAll(true)
    } catch (err) {
      setFixAllError(errorMessage(err, t('수정하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setFixingAll(false)
    }
  }
  const run = async () => {
    if (!artifact) return
    setBusy(true)
    setError(null)
    try {
      const row = await artifactsApi.critique(artifact.id)
      // Also onto the prop: the artifacts screen renders a copy, not the store row.
      artifact.critique = (row.data as { critique?: Critique } | null)?.critique
      void loadArtifacts()
    } catch (err) {
      setError(mediaFailure(err, t('검토하지 못했습니다. 잠시 뒤 다시 시도하세요.'), t))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dropdown
      // Opens rightward: leftward the 320px list gets clipped.
      align="left"
      trigger={() => (
        <button type="button" aria-label={t('검사 결과')}>
          <Badge tone={wrong.length > 0 ? 'warn' : undefined}>
            {wrong.length > 0 ? <TriangleAlert size={10} /> : <Sparkles size={10} />}
            {wrong.length > 0
              ? t('수정할 곳 {n}').replace('{n}', String(wrong.length))
              : all.length > 0
                ? t('확인할 곳 {n}').replace('{n}', String(all.length))
                : t('검토')}
          </Badge>
        </button>
      )}
    >
      <div className="w-80">
        {/* Above the list: stays visible while it scrolls. */}
        {onFixAll && all.length > 1 && (
          <div className="border-b border-line px-2 py-2">
            {fixedAll ? (
              <p className="flex items-center gap-1.5 px-0.5 text-sm text-success">
                <Check size={13} />
                {t('모두 수정했습니다.')}
              </p>
            ) : (
              <Button size="sm" onClick={() => void fixAll()} disabled={fixingAll}>
                {fixingAll && <Loader2 size={13} className="animate-spin" />}
                {fixingAll
                  ? t('수정하는 중입니다…')
                  : t('모두 수정 ({n})').replace('{n}', String(all.length))}
              </Button>
            )}
            {fixAllError && <p className="mt-1 px-0.5 text-sm text-danger">{fixAllError}</p>}
          </div>
        )}

        {lint.length > 0 && (
          <>
            <MenuLabel>{t('자동 검사')}</MenuLabel>
            <ul className="max-h-48 overflow-auto px-1">
              {lint.map((finding, index) => (
                <Finding
                  key={`lint-${finding.rule}-${index}`}
                  finding={finding}
                  onFix={onFix && (() => onFix(finding))}
                />
              ))}
            </ul>
          </>
        )}

        {reviewable && (
          <>
            <MenuLabel>
              {critique
                ? `${t('검토')} ${critique.score.toFixed(1)}/10`
                : t('검토')}
            </MenuLabel>
            {critique ? (
              critique.findings.length > 0 ? (
                <ul className="max-h-48 overflow-auto px-1">
                  {critique.findings.map((finding, index) => (
                    <Finding
                      key={`critique-${index}`}
                      finding={finding}
                      onFix={onFix && (() => onFix(finding))}
                    />
                  ))}
                </ul>
              ) : (
                <p className="px-2.5 pb-2 text-sm text-faint">
                  {t('수정할 부분을 찾지 못했습니다.')}
                </p>
              )
            ) : (
              <p className="px-2.5 pb-1.5 text-sm text-faint">
                {t('작성자와 다른 시각에서 문서를 검토합니다. 모델을 한 번 호출합니다.')}
              </p>
            )}
            <div className="px-2 pt-1 pb-2">
              <Button size="sm" onClick={() => void run()} disabled={busy}>
                {busy ? t('읽는 중…') : critique ? t('다시 검토') : t('검토 요청')}
              </Button>
            </div>
            {error && <p className="px-2.5 pb-2 text-sm text-danger">{error}</p>}
          </>
        )}
      </div>
    </Dropdown>
  )
}
