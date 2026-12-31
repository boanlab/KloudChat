import {
  Bell, ChevronLeft, ChevronRight, KeyRound, LogOut, NotebookPen, ShieldCheck, SlidersHorizontal, Smartphone, Sparkles, UserRound,
} from 'lucide-react'
import { useEffect, useRef } from 'react'
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { PageBody } from '@/components/layout/AppShell'
import { TopBar } from '@/components/layout/TopBar'
import { Button, PageHeader } from '@/components/ui'
import { LegalLinks } from '@/components/auth/LegalLinks'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { cn } from '@/lib/utils'
import { useStore } from '@/store/useStore'
import { AccessTab } from './settings/AccessTab'
import { AppTab } from './settings/AppTab'
import { KeysTab } from './settings/KeysTab'
import { NotificationsTab } from './settings/NotificationsTab'
import { PersonalizationTab } from './settings/PersonalizationTab'
import { PreferencesTab } from './settings/PreferencesTab'
import { ProfileTab } from './settings/ProfileTab'
import { MemoryPage } from './MemoryPage'
import { useT } from '@/lib/useT'

const tabs = [
  { to: '/settings', label: '프로필', end: true, icon: UserRound },
  { to: '/settings/preferences', label: '환경설정', end: false, icon: SlidersHorizontal },
  { to: '/settings/personalization', label: '개인 맞춤 설정', end: false, icon: Sparkles },
  { to: '/settings/memory', label: '메모리', end: false, icon: NotebookPen },
  { to: '/settings/notifications', label: '알림', end: false, icon: Bell },
  { to: '/settings/access', label: '보안', end: false, icon: ShieldCheck },
  { to: '/settings/app', label: '앱', end: false, icon: Smartphone },
  { to: '/settings/keys', label: 'API 키', end: false, icon: KeyRound },
]

/** A phone's settings start: the sections as a list, each opening its own page. */
function SettingsList({ onLogout }: { onLogout: () => void }) {
  const t = useT()
  const user = useStore((s) => s.user)
  const row = 'flex min-h-11 w-full items-center gap-3 border-b border-line px-3.5 py-2.5 text-left text-base last:border-b-0'
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 px-1">
        <span
          aria-hidden
          className="grid size-10 shrink-0 place-items-center rounded-full text-md font-semibold text-white"
          style={{ background: user?.avatarColor }}
        >
          {user?.name?.[0]}
        </span>
        <span className="min-w-0">
          <span className="block truncate text-base font-medium">{user?.name}</span>
          <span className="block truncate text-sm text-muted">{user?.email}</span>
        </span>
      </div>
      <nav aria-label={t('설정 메뉴')} className="overflow-hidden rounded-card border border-line bg-panel">
        {tabs.map(({ to, label, icon: Icon }) => (
          <Link key={to} to={to === '/settings' ? '/settings/profile' : to} className={row}>
            <Icon size={16} className="shrink-0 text-muted" aria-hidden />
            <span className="flex-1">{t(label)}</span>
            <ChevronRight size={15} className="shrink-0 text-faint" aria-hidden />
          </Link>
        ))}
      </nav>
      <button type="button" onClick={onLogout} className={'flex min-h-11 w-full items-center gap-3 rounded-card border border-line bg-panel px-3.5 py-2.5 text-left text-base text-danger'}>
        <LogOut size={16} className="shrink-0" aria-hidden />
        {t('로그아웃')}
      </button>
    </div>
  )
}

export function SettingsPage() {
  const t = useT()
  const { logout } = useStore()
  const legal = useStore((s) => s.legal)
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const phone = useMediaQuery('(max-width: 40rem)')
  const section = tabs.find((tab) => tab.to === pathname) ?? tabs[0]
  const signOut = async () => {
    await logout()
    navigate('/')
  }
  const strip = useRef<HTMLElement>(null)
  // Phone: tabs scroll; keep the open one in view.
  useEffect(() => {
    strip.current?.querySelector<HTMLElement>('[aria-current="page"]')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [pathname])

  const sections = (
    <Routes>
      <Route index element={<ProfileTab />} />
      <Route path="profile" element={<ProfileTab />} />
      <Route path="preferences" element={<PreferencesTab />} />
      <Route path="personalization" element={<PersonalizationTab />} />
      <Route path="memory" element={<MemoryPage embedded />} />
      <Route path="themes" element={<Navigate to="/settings" replace />} />
      <Route path="keys" element={<KeysTab />} />
      <Route path="access" element={<AccessTab />} />
      <Route path="notifications" element={<NotificationsTab />} />
      <Route path="app" element={<AppTab />} />
      <Route path="*" element={<Navigate to="/settings" replace />} />
    </Routes>
  )

  if (phone) {
    const list = pathname.replace(/\/$/, '') === '/settings'
    return (
      <>
        <TopBar
          left={list ? <h1 className="text-base font-medium">{t('설정')}</h1> : (
            <span className="flex min-w-0 items-center gap-1">
              <Link to="/settings" aria-label={t('설정으로 돌아가기')} className="-ml-1 grid size-8 shrink-0 place-items-center text-muted">
                <ChevronLeft size={18} />
              </Link>
              <h1 className="truncate text-base font-medium">{t(section.label)}</h1>
            </span>
          )}
        />
        <PageBody>{list ? (
          <>
            <SettingsList onLogout={() => void signOut()} />
            <LegalLinks items={legal} className="mt-5 px-1" />
          </>
        ) : sections}</PageBody>
      </>
    )
  }

  return (
    <>
      <TopBar left={<span className="text-base font-medium">{t('설정')}</span>} />
      <PageBody>
        <PageHeader
          title={t('설정')}
          action={
            <Button
              variant="danger"
              onClick={() => void signOut()}
            >
              <LogOut size={15} />
              {t('로그아웃')}
            </Button>
          }
        />

        {/* Page links, not tabs: own addresses; NavLink sets aria-current. A phone scrolls them in one row. */}
        <nav ref={strip} aria-label={t('설정 메뉴')} className="mb-5 flex gap-1 overflow-x-auto border-b border-line [scrollbar-width:none] max-sm:pr-8 max-sm:[mask-image:linear-gradient(to_right,#000_calc(100%_-_2rem),transparent)]">
          {tabs.map((tab) => (
            <NavLink
              key={tab.to}
              to={tab.to}
              end={tab.end}
              className={({ isActive }) =>
                cn(
                  '-mb-px shrink-0 border-b-2 px-3 py-2 text-base font-medium whitespace-nowrap transition-colors',
                  isActive || (tab.end && pathname === '/settings/profile')
                    ? 'border-accent text-fg'
                    : 'border-transparent text-muted hover:text-fg',
                )
              }
            >
              {t(tab.label)}
            </NavLink>
          ))}
        </nav>

        {sections}
        <LegalLinks items={legal} className="mt-8 border-t border-line pt-3" />
      </PageBody>
    </>
  )
}
