import { PanelLeft, SquarePen } from 'lucide-react'
import type { ReactNode } from 'react'
import { useMatch, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui'
import { usePhoneDrawer } from '@/lib/useMediaQuery'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'
import { DisplayControls } from './DisplayControls'

export function TopBar({ left, right }: { left?: ReactNode; right?: ReactNode }) {
  const cycleSidebar = useStore((s) => s.cycleSidebar)
  const t = useT()
  const navigate = useNavigate()
  const inConversation = !!useMatch('/s/:sessionId')
  const drawer = usePhoneDrawer()

  return (
    /* No `backdrop-filter`: it would become the containing block for the
       fixed-position dialogs opened from this bar. */
    <header className="flex h-13 min-w-0 shrink-0 items-center gap-2 border-b border-line bg-bg px-3 max-sm:px-2">
      <Button
        variant="ghost"
        size="icon"
        onClick={cycleSidebar}
        aria-label={t('사이드바 열기·닫기')}
        title={t('사이드바 접기/펼치기')}
      >
        <PanelLeft size={16} />
      </Button>
      <div className="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">{left}</div>
      {/* Phones: icon buttons; aria-label/title keep the name. */}
      <div className="flex shrink-0 items-center gap-1.5 max-sm:gap-0.5 max-sm:[&>button]:w-8 max-sm:[&>button]:gap-0 max-sm:[&>button]:overflow-hidden max-sm:[&>button]:px-0 max-sm:[&>button]:text-[0px] max-sm:[&>button_span]:sr-only max-sm:[&>span]:hidden">
        {right}
        {drawer ? (
          inConversation && (
            <Button variant="ghost" size="icon" onClick={() => navigate('/')} aria-label={t('새 대화')} title={t('새 대화')}>
              <SquarePen size={16} />
            </Button>
          )
        ) : (
          <DisplayControls />
        )}
      </div>
    </header>
  )
}
