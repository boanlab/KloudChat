import { Code2,
  ChartColumn,
  ChevronDown,
  Activity,
  Flag,
  History,
  LogOut,
  Megaphone,
  Server,
  Keyboard,
  Settings,
  Shield,
  SlidersHorizontal,
  ShieldCheck,
  Terminal as TerminalIcon,
} from 'lucide-react'
import { useMatch, useNavigate } from 'react-router-dom'
import { Dropdown, MenuItem, MenuLabel, MenuSeparator } from '@/components/ui'
import { useUnreadAnnouncements } from '@/lib/announcements'
import { useIssues } from '@/lib/issues'
import { usePhone } from '@/lib/useMediaQuery'
import { useT } from '@/lib/useT'
import { isMac } from '@/lib/shortcuts'
import { useStore } from '@/store/useStore'
import { openShortcuts } from './KeyboardShortcuts'

/** Shared account menu for sidebar and top bar. */
function AccountItems() {
  const navigate = useNavigate()
  const phone = usePhone()
  const t = useT()
  const user = useStore((s) => s.user)
  const logout = useStore((s) => s.logout)
  const pendingUsers = useStore((s) => s.usersPage?.summary.pending ?? 0)
  const unreadIssues = useIssues((s) => s.unread)
  const alerts = useIssues((s) => s.alerts)
  const unreadNotices = useUnreadAnnouncements()
  // Current conversation, attachable to a 「문의·신고」 report.
  const sessionId = useMatch('/s/:sessionId')?.params.sessionId

  return (
    <>
      <MenuLabel>{t('워크스페이스')}</MenuLabel>
      <MenuItem icon={<SlidersHorizontal size={14} />} onClick={() => navigate('/customize')}>
        {t('사용자 지정')}
      </MenuItem>
      <MenuItem icon={<History size={14} />} onClick={() => navigate('/history')}>
        {t('대화 기록')}
      </MenuItem>
      <MenuSeparator />
      <MenuLabel>{t('계정')}</MenuLabel>
      <MenuItem icon={<Settings size={14} />} onClick={() => navigate('/settings')}>
        {t('설정')}
      </MenuItem>
      <MenuItem icon={<ChartColumn size={14} />} onClick={() => navigate('/usage')}>
        {t('사용량')}
      </MenuItem>
      <MenuItem
        icon={<Megaphone size={14} />}
        onClick={() => navigate('/announcements')}
        hint={unreadNotices > 0 ? `${t('새 공지')} ${unreadNotices}` : undefined}
      >
        {t('공지사항')}
      </MenuItem>
      <MenuItem
        icon={<Flag size={14} />}
        // New answers open on them: older ones may sit past the first page.
        onClick={() => navigate(unreadIssues > 0 ? '/issues?unread=1' : '/issues', { state: sessionId ? { sessionId } : null })}
        hint={unreadIssues > 0 ? `${t('새 답변')} ${unreadIssues}` : undefined}
      >
        {t('문의·신고')}
      </MenuItem>
      {/* No keyboard to use them with. */}
      {!phone && <MenuItem icon={<Keyboard size={14} />} onClick={openShortcuts} hint={`${isMac() ? '⌘' : 'Ctrl'} /`}>
        {t('키보드 단축키')}
      </MenuItem>}
      <MenuSeparator />
      <MenuLabel>{t('개발자 도구')}</MenuLabel>
      <MenuItem icon={<TerminalIcon size={14} />} onClick={() => navigate('/agent-setup')}>
        {t('AI 에이전트 연동')}
      </MenuItem>
      <MenuItem icon={<Code2 size={14} />} onClick={() => navigate('/api-setup')}>
        {t('API 연동')}
      </MenuItem>
      {user?.role === 'admin' && (
        <>
          <MenuSeparator />
          <MenuLabel>{t('관리')}</MenuLabel>
          {/* What waits for an administrator first, then the figures, then the settings. */}
          <MenuItem
            icon={<Shield size={14} />}
            onClick={() => navigate('/admin/users')}
            hint={pendingUsers > 0 ? `${t('승인 대기')} ${pendingUsers}` : undefined}
          >
            {t('사용자 관리')}
          </MenuItem>
          <MenuItem icon={<Flag size={14} />} onClick={() => navigate('/admin/issues')}>
            {t('문의·신고 관리')}
          </MenuItem>
          <MenuItem icon={<Megaphone size={14} />} onClick={() => navigate('/admin/announcements')}>
            {t('공지사항 관리')}
          </MenuItem>
          <MenuItem icon={<ChartColumn size={14} />} onClick={() => navigate('/admin/usage')}>
            {t('사용량 조회')}
          </MenuItem>
          <MenuItem icon={<Activity size={14} />} onClick={() => navigate('/admin/performance')}>
            {t('성능 모니터링')}
          </MenuItem>
          <MenuItem icon={<ShieldCheck size={14} />} onClick={() => navigate('/admin/governance')}
            hint={alerts > 0 ? `${t('보안 알림')} ${alerts}` : undefined}
          >
            {t('감사 로그')}
          </MenuItem>
          <MenuItem icon={<Server size={14} />} onClick={() => navigate('/admin/system')}>
            {t('시스템 설정')}
          </MenuItem>
        </>
      )}
      <MenuSeparator />
      <MenuItem danger icon={<LogOut size={14} />} onClick={() => void logout()}>
        {t('로그아웃')}
      </MenuItem>
    </>
  )
}

/** Sidebar footer: avatar, name, email, pending-approval count. */
export function AccountMenu() {
  const t = useT()
  const user = useStore((s) => s.user)
  const pendingUsers = useStore((s) => s.usersPage?.summary.pending ?? 0)
  const unreadIssues = useIssues((s) => s.unread)
  const alerts = useIssues((s) => s.alerts)
  const unreadNotices = useUnreadAnnouncements()

  return (
    <Dropdown
      align="left"
      className="min-w-56"
      trigger={() => (
        <button
          aria-label={`${t('계정 메뉴')} · ${user?.email ?? ''}`}
          className="flex w-full items-center gap-2.5 rounded-control px-2 py-1.5 text-left transition-colors hover:bg-elevated"
        >
          <span
            className="grid size-7 shrink-0 place-items-center rounded-full text-sm font-semibold text-white"
            style={{ background: user?.avatarColor }}
          >
            {user?.name?.[0] ?? 'U'}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-base font-medium">{user?.name}</span>
            <span className="block truncate text-xs text-faint">{user?.email}</span>
          </span>
          {alerts > 0 && (
            <span
              aria-label={t('보안 알림 {n}건').replace('{n}', String(alerts))}
              className="shrink-0 rounded-control bg-danger/15 px-1.5 text-xs font-medium text-danger"
            >
              {alerts}
            </span>
          )}
          {user?.role === 'admin' && pendingUsers > 0 && (
            <span
              aria-label={t('승인 대기 {n}건').replace('{n}', String(pendingUsers))}
              className="shrink-0 rounded-control bg-warn/15 px-1.5 text-xs font-medium text-warn"
            >
              {pendingUsers}
            </span>
          )}
          {unreadNotices > 0 && (
            <span
              aria-label={t('새 공지 {n}건').replace('{n}', String(unreadNotices))}
              className="size-2 shrink-0 rounded-full bg-accent"
              role="img"
            />
          )}
          {unreadIssues > 0 && (
            <span
              aria-label={t('신고 답변 {n}건').replace('{n}', String(unreadIssues))}
              className="shrink-0 rounded-control bg-accent px-1.5 text-xs font-medium text-white"
            >
              {unreadIssues}
            </span>
          )}
          <ChevronDown size={14} className="shrink-0 text-faint" />
        </button>
      )}
    >
      <AccountItems />
    </Dropdown>
  )
}

/** Top-bar form: avatar only, same menu. */
export function AccountMenuCompact() {
  const t = useT()
  const user = useStore((s) => s.user)
  const pendingUsers = useStore((s) => s.usersPage?.summary.pending ?? 0)
  const unreadIssues = useIssues((s) => s.unread)
  const alerts = useIssues((s) => s.alerts)
  const unreadNotices = useUnreadAnnouncements()

  return (
    <Dropdown
      align="left"
      className="min-w-56"
      trigger={() => (
        <button
          aria-label={`${t('계정 메뉴')} · ${user?.email ?? ''}`}
          title={user?.email ?? t('계정 메뉴')}
          className="relative grid size-7 shrink-0 place-items-center rounded-full text-sm font-semibold text-white transition-opacity hover:opacity-85"
          style={{ background: user?.avatarColor }}
        >
          {user?.name?.[0] ?? 'U'}
          {((user?.role === 'admin' && pendingUsers > 0) || unreadIssues > 0 || unreadNotices > 0 || alerts > 0) && (
            <span className={`absolute -top-0.5 -right-0.5 size-2 rounded-full ring-2 ring-bg ${alerts > 0 ? 'bg-danger' : unreadIssues > 0 || unreadNotices > 0 ? 'bg-accent' : 'bg-warn'}`} />
          )}
        </button>
      )}
    >
      <div className="border-b border-line px-2.5 pt-1.5 pb-2">
        <p className="truncate text-base font-medium">{user?.name}</p>
        <p className="truncate text-xs text-faint">{user?.email}</p>
      </div>
      <AccountItems />
    </Dropdown>
  )
}
