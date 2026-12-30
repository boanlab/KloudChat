import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { PageBody } from '@/components/layout/AppShell'
import { TopBar } from '@/components/layout/TopBar'
import { Button, EmptyState } from '@/components/ui'
import { Composer } from '@/components/chat/Composer'
import { StartHeading } from '@/components/chat/EmptyStart'
import { isMediaKind, kindMeta, kindOrder } from '@/lib/kinds'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { cn } from '@/lib/utils'
import { useStore } from '@/store/useStore'
import type { ReportOutput, SessionKind, SlidesOutput } from '@/types'
import { useT } from '@/lib/useT'

/** Surfaces whose files are read-only at phone width; chat still makes them on request. */
const FILE_SURFACES: SessionKind[] = ['report', 'sheet', 'slides']

export function HomePage({ initialKind }: { initialKind?: SessionKind }) {
  const t = useT()
  const navigate = useNavigate()
  const { user, enabledKinds } = useStore()
  // /new/image and /new/av open the chat with that maker on.
  const making = initialKind && isMediaKind(initialKind) ? initialKind : undefined
  const [kind, setKind] = useState<SessionKind>(making ? 'chat' : initialKind ?? 'chat')

  // `/` and `/new/:kind` share the mount: resync the kind on route change.
  useEffect(() => {
    if (initialKind) setKind(isMediaKind(initialKind) ? 'chat' : initialKind)
  }, [initialKind])

  /** The file picked per surface (null: the request decides). */
  const picked = useStore((s) => s.outputPick)
  const setOutputPick = useStore((s) => s.setOutputPick)
  // A deep link picks the file: /new/report?format=hwp, /new/slides?format=pptx.
  const [params] = useSearchParams()
  const linkedFormat = params.get('format')
  useEffect(() => {
    if (!linkedFormat) return
    if (initialKind === 'report' && ['hwp', 'docx'].includes(linkedFormat)) {
      setOutputPick('report', linkedFormat as ReportOutput)
    } else if (initialKind === 'slides' && ['pptx'].includes(linkedFormat)) {
      setOutputPick('slides', linkedFormat as SlidesOutput)
    }
  }, [initialKind, linkedFormat, setOutputPick])

  const openArtifact = useStore((s) => s.openArtifact)
  useEffect(() => {
    openArtifact(null)
  }, [openArtifact])

  const surfaces = kindOrder.filter((k) => enabledKinds.includes(k) && !isMediaKind(k))
  // Disabled kind by URL: explained, no silent fallback.
  const offHere = initialKind !== undefined && !enabledKinds.includes(initialKind)
  const active = surfaces.includes(kind) ? kind : (surfaces[0] ?? 'chat')
  // The width at which the editors turn read-only. A surface opened by its link keeps its chip.
  const readOnlyWidth = useMediaQuery('(max-width: 40rem)')
  const chips = readOnlyWidth && surfaces.includes('chat')
    ? surfaces.filter((k) => k === active || !FILE_SURFACES.includes(k))
    : surfaces

  if (offHere) {
    const meta = kindMeta[initialKind]
    const Icon = meta.icon
    const canSwitch = user?.role === 'admin'
    return (
      <>
        <TopBar left={<span className="text-base font-medium">{t('홈')}</span>} />
        <PageBody>
          <EmptyState
            icon={<Icon size={18} />}
            title={t('{kind} 기능이 꺼져 있습니다').replace('{kind}', t(meta.label))}
            headingLevel="h1"
            description={
              canSwitch
                ? t('시스템 › 기능에서 켤 수 있습니다.')
                : t('사용하려면 관리자에게 문의하세요.')
            }
            action={
              <div className="flex gap-2">
                {canSwitch && (
                  <Button variant="primary" onClick={() => navigate('/admin/system/features')}>
                    {t('기능 설정 열기')}
                  </Button>
                )}
                <Button variant={canSwitch ? 'secondary' : 'primary'} onClick={() => navigate('/')}>
                  {t('홈으로')}
                </Button>
              </div>
            }
          />
        </PageBody>
      </>
    )
  }

  return (
    <>
      <TopBar left={<span className="text-base font-medium">{t('홈')}</span>} />
      {/* The composer sits at the bottom, where a conversation keeps it; the greeting and the surfaces centre above it. */}
      <div className="min-h-0 flex-1 overflow-y-auto" data-testid="home-scroll">
      <div className="mx-auto flex min-h-full w-full max-w-5xl flex-col justify-center px-4 py-6 sm:px-6 short:py-2">
        {/* Centred in the room above the dock; a short screen keeps it for screen readers only. */}
        <div className="mb-6 text-center short:sr-only">
          <StartHeading title={t('안녕하세요, {name}님').replace('{name}', user?.name ?? '')} subtitle={t('무엇을 만들까요?')} />
        </div>
        {chips.length > 1 && (
        <div className="flex flex-wrap justify-center gap-1.5">
          {/* The surfaces; an HWP, Word or PowerPoint document beside them is a chat with a
              file, not a surface. */}
          <div role="group" aria-label={t('만들 항목')} className="contents">
            {chips.map((k) => {
              const meta = kindMeta[k]
              const Icon = meta.icon
              const on = k === active
              return (
                <button
                  key={k}
                  onClick={() => setKind(k)}
                  aria-pressed={on}
                  title={t(meta.tagline)}
                  className={cn(
                    'flex shrink-0 items-center gap-1.5 rounded-control border px-2.5 py-1.5 text-base transition-colors',
                    on
                      ? 'border-accent bg-accent-soft text-accent'
                      : 'border-line text-muted hover:bg-elevated hover:text-fg',
                  )}
                >
                  <Icon size={14} style={{ color: on ? undefined : meta.color }} />
                  {t(meta.label)}
                </button>
              )
            })}
          </div>
        </div>
        )}
      </div>
      </div>

      <div className="shrink-0 pt-2" data-testid="home-dock">
        {/* `key` remount per surface: draft, attachments, skill pick are per surface. */}
        <Composer
          key={`${active}:${making ?? ''}`}
          sessionId={null}
          kind={active}
          startMaking={making}
          autoFocus
          output={active === 'report' || active === 'slides' ? picked[active] : null}
          onPickOutput={active === 'report' || active === 'slides'
            ? (value) => setOutputPick(active, value)
            : undefined}
        />
      </div>
    </>
  )
}

