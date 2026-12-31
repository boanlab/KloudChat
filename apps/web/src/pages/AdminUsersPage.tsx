import {
  Check,
  Download,
  IdCard,
  MoreHorizontal,
  SlidersHorizontal,
  KeyRound,
  UserPen,
  Loader2,
  RefreshCw,
  Search,
  Shield,
  ShieldOff,
  Trash2,
  UserX,
  X, UserPlus,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { PipelineApprovals } from '@/components/agents/PipelineEditor'
import { SkillApprovals } from '@/components/customize/SkillApprovals'
import { PageBody } from '@/components/layout/AppShell'
import { TopBar } from '@/components/layout/TopBar'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  Field,
  Input,
  Dropdown,
  MenuItem,
  MenuSeparator,
  Modal,
  PageHeader,
  Tabs,
} from '@/components/ui'
import { CreateUserDialog } from '@/components/admin/CreateUserDialog'
import { CreditBar, UserDetail } from '@/components/admin/UserDetail'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { adminApi, ApiError, errorMessage, type AdminKeys } from '@/lib/api'
import { cn, formatCompact, formatDate, relativeTime } from '@/lib/utils'
import { Pager } from '@/components/ui/Pager'
import { SortHeader } from '@/components/ui/DataTable'
import { CopyButton } from '@/components/ui/CopyButton'
import { useStore } from '@/store/useStore'
import type { User, UserSort, UserStatus } from '@/types'
import { useT } from '@/lib/useT'
import { USER_STATUS_LABEL } from '@/lib/userStatus'
import { RelTime } from '@/components/ui/RelTime'

const statusTone = {
  active: 'success',
  pending: 'warn',
  suspended: 'danger',
} as const

const statusLabel = USER_STATUS_LABEL

/** Preset allowances; 1 credit = $0.00001. */
const PLANS = [
  { label: '기본', credits: 500_000 },
  { label: '연구', credits: 2_000_000 },
  { label: '대규모', credits: 5_000_000 },
]

type Tab = UserStatus | 'all'
const TABS: Tab[] = ['all', 'pending', 'active', 'suspended']
const SORTS: UserSort[] = ['name', 'status', 'credits', 'last_active']
const DEFAULT_SORT: UserSort = 'status'
/** The order a column opens in: names A→Z, status pending first, the largest and latest first. */
const FIRST_ORDER: Record<UserSort, 'asc' | 'desc'> = {
  name: 'asc',
  status: 'asc',
  credits: 'desc',
  last_active: 'desc',
}
const PAGE_SIZE = 50

/** Tab, search, sort and page live in the address: a reload or 뒤로 keeps them. */
function useListParams() {
  const [params, setParams] = useSearchParams()
  const tabParam = params.get('tab') as Tab | null
  const sortParam = params.get('sort') as UserSort | null
  const tab: Tab = tabParam && TABS.includes(tabParam) ? tabParam : 'all'
  const sort: UserSort = sortParam && SORTS.includes(sortParam) ? sortParam : DEFAULT_SORT
  const order: 'asc' | 'desc' =
    params.get('order') === 'desc' ? 'desc' : params.get('order') === 'asc' ? 'asc' : FIRST_ORDER[sort]
  const page = Math.max(1, Math.floor(Number(params.get('page'))) || 1)
  const q = params.get('q') ?? ''
  /** Sets the given keys; a default value leaves the address. A change other than the page
   *  starts again at page 1. */
  const update = (
    changes: Partial<{ tab: Tab; q: string; sort: UserSort; order: 'asc' | 'desc'; page: number }>,
    replace = false,
  ) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        const put = (key: string, value: string, fallback: string) =>
          value === fallback ? next.delete(key) : next.set(key, value)
        if (changes.tab !== undefined) put('tab', changes.tab, 'all')
        if (changes.q !== undefined) put('q', changes.q.trim(), '')
        const nextSort = changes.sort ?? sort
        if (changes.sort !== undefined) put('sort', changes.sort, DEFAULT_SORT)
        if (changes.order !== undefined) put('order', changes.order, FIRST_ORDER[nextSort])
        if (changes.page !== undefined) put('page', String(changes.page), '1')
        else next.delete('page')
        return next
      },
      { replace },
    )
  return { tab, sort, order, page, q, update }
}


export function AdminUsersPage() {
  const t = useT()
  const {
    user,
    users,
    usersLoading,
    usersPage,
    usersQuery,
    loadUsers,
    approveUser,
    rejectUser,
    suspendUser,
    reinstateUser,
    rotateLitellmKey,
    removeUser,
    setUserModels,
    models,
    setUserCredits,
    setUserRole,
    updateUser,
    resetUserPassword,
    replaceLitellmKey,
    setToast,
    lang,
    passwordMinLength,
  } = useStore()
  const { tab: filter, sort, order, page, q, update } = useListParams()
  // What is typed; it reaches the address (and the server) a moment after typing stops.
  const [query, setQuery] = useState(q)
  const [editing, setEditing] = useState<User | null>(null)
  // 정보 수정: name, address, password reset.
  const [creating, setCreating] = useState(false)
  const [profile, setProfile] = useState<User | null>(null)
  const [draftName, setDraftName] = useState('')
  const [draftEmail, setDraftEmail] = useState('')
  const [draftPassword, setDraftPassword] = useState('')
  const [profileNote, setProfileNote] = useState<string | null>(null)
  const [profileError, setProfileError] = useState<string | null>(null)
  // 키 관리: own key (reissue/replace) and the person's keys (revoke).
  const [keysFor, setKeysFor] = useState<User | null>(null)
  const [keys, setKeys] = useState<AdminKeys | null>(null)
  const [keyDraft, setKeyDraft] = useState('')
  const [keyNote, setKeyNote] = useState<string | null>(null)
  const [keyError, setKeyError] = useState<string | null>(null)
  const [confirmRotate, setConfirmRotate] = useState(false)
  const [revokingKey, setRevokingKey] = useState<AdminKeys['named'][number] | null>(null)
  const [rotated, setRotated] = useState<{ id: string; preview: string | null } | null>(null)
  const loadKeys = async (id: string) => {
    try {
      setKeys(await adminApi.userKeys(id))
    } catch (err) {
      setKeyError(errorMessage(err, t('키 목록을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    }
  }
  const openKeys = (u: User) => {
    setKeysFor(u)
    setKeys(null)
    setKeyDraft('')
    setKeyNote(null)
    setKeyError(null)
    setConfirmRotate(false)
    void loadKeys(u.id)
  }
  // Whole catalogue for the restriction picker; the store holds the caller's own.
  const [catalogue, setCatalogue] = useState<{ id: string; label: string }[] | null>(null)
  const [deleting, setDeleting] = useState<User | null>(null)
  // 정지 asks first: signs the person out.
  const [suspending, setSuspending] = useState<User | null>(null)
  // 관리자 지정·해제 asks first: it changes what the account can see and do.
  const [promoting, setPromoting] = useState<User | null>(null)
  const [purgeFiles, setPurgeFiles] = useState(true)
  const [restricting, setRestricting] = useState<User | null>(null)
  const [draftCredits, setDraftCredits] = useState('')
  const [busy, setBusy] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [economics, setEconomics] = useState({ perUsd: 100_000, budgetHeadroom: 0.2 })

  useEffect(() => {
    void loadUsers({ status: filter, q, sort, order, page, limit: PAGE_SIZE })
  }, [loadUsers, filter, q, sort, order, page])

  // 뒤로 to another search: the box follows the address.
  useEffect(() => {
    setQuery((typed) => (typed.trim() === q ? typed : q))
  }, [q])
  useEffect(() => {
    if (query.trim() === q) return
    const timer = window.setTimeout(() => update({ q: query }, true), 250)
    return () => window.clearTimeout(timer)
    // `update` is rebuilt every render; the address it writes is what matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, q])

  // A page past the end (after a delete, or an old link): the last page instead.
  const pages = usersPage ? Math.max(1, Math.ceil(usersPage.total / usersPage.limit)) : 1
  const answered =
    !usersLoading &&
    usersQuery?.status === filter &&
    usersQuery.q === q &&
    usersQuery.sort === sort &&
    usersQuery.order === order &&
    usersQuery.page === page
  useEffect(() => {
    if (answered && usersPage && page > pages) update({ page: pages }, true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [answered, usersPage, page, pages])

  const [exporting, setExporting] = useState(false)
  const [ticked, setTicked] = useState<Set<string>>(new Set())
  const [bulk, setBulk] = useState<'approve' | 'reject' | null>(null)
  const [bulkDone, setBulkDone] = useState<string | null>(null)
  useEffect(() => setTicked(new Set()), [filter, q, sort, order, page])
  const tickedRows = users.filter((u) => ticked.has(u.id))
  const tickedPending = tickedRows.filter((u) => u.status === 'pending')
  const allTicked = users.length > 0 && users.every((u) => ticked.has(u.id))
  const tick = (id: string) =>
    setTicked((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  const runBulk = async (kind: 'approve' | 'reject') => {
    const rows = tickedPending
    setBulk(null)
    let done = 0
    const failed: typeof rows = []
    setBulkDone(null)
    for (const u of rows) {
      if (await run(u.id, () => (kind === 'approve' ? approveUser(u.id) : rejectUser(u.id)))) done += 1
      else failed.push(u)
    }
    // the ones that failed stay ticked
    setTicked(new Set(failed.map((u) => u.id)))
    if (done) setBulkDone(kind === 'approve' ? t.n('{n}명을 승인했습니다.', done) : t.n('{n}명의 가입을 반려했습니다.', done))
    if (failed.length) setError(t('처리하지 못한 계정: {names}').replace('{names}', failed.map((u) => u.name || u.email).join(', ')))
  }
  const exportCsv = async () => {
    setExporting(true)
    try {
      await adminApi.usersCsv({ status: filter, q, sort, order })
    } catch (err) {
      setToast({ text: errorMessage(err, t('CSV로 내보내지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
    } finally {
      setExporting(false)
    }
  }

  const onSort = (column: UserSort) =>
    update(
      column === sort
        ? { order: order === 'asc' ? 'desc' : 'asc' }
        : { sort: column, order: FIRST_ORDER[column] },
    )

  useEffect(() => {
    adminApi.catalogue().then(setCatalogue).catch(() => setCatalogue(null))
    adminApi
      .settings()
      .then((s) => s.credits && setEconomics(s.credits))
      .catch(() => {})
  }, [])

  /** Guards double-fire, surfaces failure. */
  const run = async (id: string, action: () => Promise<void>): Promise<boolean> => {
    if (busy.includes(id)) return false
    setBusy((b) => [...b, id])
    setError(null)
    try {
      await action()
      return true
    } catch (err) {
      setError(errorMessage(err, t('요청을 처리하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
      return false
    } finally {
      setBusy((b) => b.filter((x) => x !== id))
    }
  }

  const visible = users
  const summary = usersPage?.summary
  const counts = usersPage?.counts
  const totalGranted = summary?.creditsGranted ?? 0
  const totalUsed = summary?.creditsUsed ?? 0
  // Pending accounts have no cycle.
  const resetDate = summary?.nextReset

  const phone = useMediaQuery('(max-width: 40rem)')
  // 상세: the account opened in the detail view lives in the address (`?user=`).
  const [params, setParams] = useSearchParams()
  const detailId = params.get('user')
  const openDetail = (u: User) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev)
      next.set('user', u.id)
      return next
    })
  const closeDetail = () =>
    setParams((prev) => {
      const next = new URLSearchParams(prev)
      next.delete('user')
      return next
    })
  const openProfile = (u: User) => {
    setProfile(u)
    setDraftName(u.name)
    setDraftEmail(u.email)
    setDraftPassword('')
    setProfileNote(null)
    setProfileError(null)
  }
  const openCredits = (u: User) => {
    setEditing(u)
    setDraftCredits(String(u.monthlyCredits))
  }

  /** The less common actions, each a labelled row; the row keeps 승인·반려 and 크레딧 in view. */
  const userMenu = (u: User) => (
    <Dropdown
      align="right"
      sheet={phone}
      className="min-w-60"
      label={t('{name} 관리').replace('{name}', u.name)}
      trigger={() => (
        <Button
          variant="ghost"
          size="icon"
          aria-label={t('{name} 관리 메뉴').replace('{name}', u.name)}
          title={t('정보 수정·모델 제한·키·권한·정지·삭제')}
          disabled={busy.includes(u.id)}
        >
          <MoreHorizontal size={15} />
        </Button>
      )}
    >
      {detailId !== u.id && (
        <MenuItem icon={<IdCard size={14} />} onClick={() => openDetail(u)}>
          {t('상세 보기')}
        </MenuItem>
      )}
      <MenuItem
        icon={<UserPen size={14} />}
        label={t('{name} 정보 수정').replace('{name}', u.name)}
        title={t('이름·이메일을 수정하거나 비밀번호를 재설정합니다')}
        onClick={() => openProfile(u)}
      >
        {t('정보 수정')}
      </MenuItem>
      <MenuItem
        icon={<SlidersHorizontal size={14} />}
        label={t('{name} 모델 제한').replace('{name}', u.name)}
        title={t('이 계정이 사용할 수 있는 모델을 제한합니다')}
        onClick={() => setRestricting(u)}
      >
        {t('모델 제한')}
      </MenuItem>
      <MenuItem
        icon={<KeyRound size={14} />}
        label={t('{name} 키 관리').replace('{name}', u.name)}
        title={t('KloudChat 키를 재발급·교체하고, 이 사용자가 발급한 키를 확인·삭제합니다')}
        onClick={() => openKeys(u)}
      >
        {t('키 관리')}
      </MenuItem>
      <MenuItem
        icon={u.role === 'admin' ? <ShieldOff size={14} /> : <Shield size={14} />}
        label={(u.role === 'admin' ? t('{name} 관리자 해제') : t('{name} 관리자로 지정')).replace('{name}', u.name)}
        title={
          u.id === user?.id
            ? t('본인의 관리자 권한은 해제할 수 없습니다')
            : u.role !== 'admin' && u.status !== 'active'
              ? t('활성 계정만 관리자로 지정할 수 있습니다')
              : u.role === 'admin'
                ? t('관리자 권한을 해제합니다')
                : t('관리자 권한을 부여합니다')
        }
        // Only an active account is made an admin; any admin can be revoked.
        disabled={u.id === user?.id || (u.role !== 'admin' && u.status !== 'active')}
        onClick={() => setPromoting(u)}
      >
        {u.role === 'admin' ? t('관리자 해제') : t('관리자로 지정')}
      </MenuItem>
      {u.status !== 'suspended' ? (
        <MenuItem
          icon={<UserX size={14} />}
          label={t('{name} 정지').replace('{name}', u.name)}
          title={u.id === user?.id ? t('본인 계정은 정지할 수 없습니다') : t('이 계정의 접속을 막습니다')}
          disabled={u.id === user?.id}
          onClick={() => setSuspending(u)}
        >
          {t('정지')}
        </MenuItem>
      ) : (
        <MenuItem
          icon={<RefreshCw size={14} />}
          label={t('{name} 정지 해제').replace('{name}', u.name)}
          title={t('이 계정이 다시 로그인할 수 있게 합니다')}
          onClick={() => void run(u.id, () => reinstateUser(u.id))}
        >
          {t('정지 해제')}
        </MenuItem>
      )}
      {/* Last and set apart: the one action that cannot be undone. */}
      <MenuSeparator />
      <MenuItem
        danger
        icon={<Trash2 size={14} />}
        label={t('{name} 계정 삭제').replace('{name}', u.name)}
        title={
          u.id === user?.id
            ? t('본인 계정은 삭제할 수 없습니다')
            : t('계정과 계정에서 만든 모든 항목을 삭제합니다. 되돌릴 수 없습니다.')
        }
        disabled={u.id === user?.id}
        onClick={() => setDeleting(u)}
      >
        {t('계정 삭제')}
      </MenuItem>
    </Dropdown>
  )

  const rowActions = (u: User) => (
    <>
      {u.status === 'pending' && (
        <Button
          size="sm"
          variant="primary"
          disabled={busy.includes(u.id)}
          onClick={() => void run(u.id, () => approveUser(u.id))}
        >
          {busy.includes(u.id) ? <Loader2 size={13} className="animate-spin" /> : <Check size={13} />}
          {t('승인')}
        </Button>
      )}
      {u.status === 'pending' && (
        <Button size="sm" variant="danger" disabled={busy.includes(u.id)} onClick={() => void run(u.id, () => rejectUser(u.id))}>
          <X size={13} />
          {t('반려')}
        </Button>
      )}
      <Button size="sm" title={t('월 크레딧 한도를 변경합니다')} onClick={() => openCredits(u)}>
        {t('크레딧')}
      </Button>
      {userMenu(u)}
    </>
  )

  /** Avatar, name (opens the detail), admin badge, address. */
  const identity = (u: User) => (
    <div className="flex min-w-0 items-center gap-2.5">
      <span
        className="grid size-7 shrink-0 place-items-center rounded-full text-xs font-semibold text-white"
        style={{ background: u.avatarColor }}
      >
        {u.name[0]}
      </span>
      <div className="min-w-0">
        <p className="flex items-center gap-1.5 font-medium">
          <button
            type="button"
            className="min-h-6 min-w-0 truncate py-0.5 text-left hover:text-accent hover:underline"
            title={t('상세 보기')}
            onClick={() => openDetail(u)}
          >
            {u.name}
          </button>
          {u.role === 'admin' && (
            <Badge tone="accent">
              <Shield size={10} />
              {t('관리자')}
            </Badge>
          )}
        </p>
        <p className="flex min-w-0 items-center gap-0.5 text-xs text-faint">
          <span className="truncate">{u.email}</span>
          <CopyButton text={u.email} label={t('이메일')} className="size-5" />
        </p>
        {/* No key: turns fall back to the application key, unattributed. */}
        <p className="mt-0.5 flex items-center gap-1 text-2xs text-faint">
          <KeyRound size={9} />
          {u.litellmKeyPreview ? (
            <span className="font-mono">{u.litellmKeyPreview}</span>
          ) : (
            <span className="text-warn">{t('전용 키 없음')}</span>
          )}
          {rotated?.id === u.id && <span className="text-success">{t('방금 재발급됨')}</span>}
        </p>
      </div>
    </div>
  )

  const statusBadges = (u: User) => (
    <>
      <Badge tone={statusTone[u.status]}>{t(statusLabel[u.status])}</Badge>
      {u.status === 'pending' && u.emailVerifiedAt === null && (
        <Badge className="ml-1" title={t('아직 확인 메일의 링크를 누르지 않았습니다. 승인하면 이메일도 확인된 것으로 처리됩니다.')}>
          {t('이메일 미확인')}
        </Badge>
      )}
    </>
  )

  return (
    <>
      <TopBar left={<span className="text-base font-medium">{t('사용자 관리')}</span>} />
      <PageBody>
        <PageHeader
          title={t('사용자 관리')}
          description={t('가입을 승인하고 월 크레딧을 설정합니다. 크레딧은 매달 1일에 다시 채워지며 이월되지 않습니다.')}
          action={
            <Button variant="primary" onClick={() => setCreating(true)}>
              <UserPlus size={14} />
              {t('계정 만들기')}
            </Button>
          }
        />

        {error && (
          <p
            role="alert"
            className="mb-4 rounded-card border border-danger/30 bg-danger/5 px-3 py-2 text-base text-danger"
          >
            {error}
          </p>
        )}

        <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            { label: t('전체 사용자'), value: summary ? summary.users.toLocaleString() : '—' },
            { label: t('승인 대기'), value: summary ? summary.pending.toLocaleString() : '—' },
            {
              label: phone ? t('사용량 / 배정량') : t('이번 달 사용량 / 배정량'),
              value: summary ? `${formatCompact(totalUsed)} / ${formatCompact(totalGranted)}` : '—',
              exact: `${totalUsed.toLocaleString()} / ${totalGranted.toLocaleString()}`,
            },
            { label: t('다음 리필'), value: resetDate ? formatDate(resetDate) : '—' },
          ].map((s: { label: string; value: string; exact?: string }) => (
            <Card key={s.label} className="px-4 py-3 max-sm:px-3">
              <p className="text-xs tracking-wide whitespace-nowrap text-faint uppercase">{s.label}</p>
              <p className="mt-1 text-xl font-semibold whitespace-nowrap tabular-nums max-sm:text-base" title={s.exact}>
                {s.value}
              </p>
            </Card>
          ))}
        </div>

        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <Tabs<UserStatus | 'all'>
            value={filter}
            onChange={(next) => update({ tab: next })}
            tabs={[
              { id: 'all', label: t('전체'), count: counts?.all },
              { id: 'pending', label: t('승인 대기'), count: counts?.pending },
              // No count on these two: four counts overrun a phone's width.
              { id: 'active', label: t('활성') },
              { id: 'suspended', label: t('정지됨') },
            ]}
          />
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search size={14} className="absolute top-1/2 left-2.5 -translate-y-1/2 text-faint" />
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t('이름 또는 이메일')}
                aria-label={t('사용자 검색')}
                className="h-8 w-56 pl-8 text-base"
              />
            </div>
            <Button
              size="sm"
              variant="secondary"
              disabled={exporting || !usersPage || usersPage.total === 0}
              title={
                !usersPage || usersPage.total === 0
                  ? t('내보낼 사용자가 없습니다')
                  : t('현재 탭·검색·정렬 조건에 맞는 모든 사용자를 CSV로 내보냅니다. 내보낸 기록은 감사 기록에 남습니다.')
              }
              onClick={() => void exportCsv()}
            >
              {exporting ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
              {t('CSV 내보내기')}
            </Button>
          </div>
        </div>

        {bulkDone && (
          <p role="status" className="mb-3 rounded-control border border-line bg-elevated px-3 py-2 text-base text-muted">
            {bulkDone}
          </p>
        )}
        {ticked.size > 0 && (
          <div
            className="mb-3 flex flex-wrap items-center gap-2 rounded-card border border-accent/30 bg-accent/5 px-3 py-2"
            data-testid="users-bulk"
          >
            <span className="text-base font-medium">{t('{n}명 선택됨').replace('{n}', String(tickedRows.length))}</span>
            <span className="text-sm text-faint">
              {t('승인 대기 {n}명').replace('{n}', String(tickedPending.length))}
            </span>
            <div className="ml-auto flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="primary"
                disabled={tickedPending.length === 0 || busy.length > 0}
                title={tickedPending.length === 0 ? t('선택한 계정 중 승인 대기 계정이 없습니다') : undefined}
                onClick={() => setBulk('approve')}
              >
                <Check size={13} />
                {t('선택 승인')}
              </Button>
              <Button
                size="sm"
                variant="danger"
                disabled={tickedPending.length === 0 || busy.length > 0}
                title={tickedPending.length === 0 ? t('선택한 계정 중 승인 대기 계정이 없습니다') : undefined}
                onClick={() => setBulk('reject')}
              >
                <X size={13} />
                {t('선택 반려')}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setTicked(new Set())}>
                {t('선택 해제')}
              </Button>
            </div>
          </div>
        )}
        <ConfirmDialog
          open={bulk !== null}
          onClose={() => setBulk(null)}
          onConfirm={() => bulk && void runBulk(bulk)}
          title={
            bulk === 'approve'
              ? t.n('{n}명을 승인할까요?', tickedPending.length)
              : t.n('{n}명의 가입을 반려할까요?', tickedPending.length)
          }
          description={
            bulk === 'approve'
              ? t('기본 플랜 크레딧으로 승인하고 계정마다 게이트웨이 키를 만듭니다. 승인 대기 상태가 아닌 계정은 건너뜁니다.')
              : t('반려한 계정은 정지되어 로그인할 수 없습니다. 승인 대기 상태가 아닌 계정은 건너뜁니다.')
          }
          confirmLabel={bulk === 'approve' ? t('승인') : t('반려')}
        />
        {/* A phone: one card per account, its actions in reach; the table on wider screens. */}
        {phone && (
          <div className="space-y-2" data-testid="user-cards" aria-busy={usersLoading || undefined}>
            {visible.length === 0 && (
              <Card className="px-4 py-8 text-center text-base text-faint">
                {usersLoading ? (
                  <Loader2 size={16} className="mx-auto animate-spin" />
                ) : !usersPage ? (
                  t('사용자를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')
                ) : (
                  t('조건에 맞는 사용자가 없습니다.')
                )}
              </Card>
            )}
            {visible.map((u) => (
              <Card
                key={u.id}
                data-user-card={u.id}
                className={cn('space-y-2.5 px-3 py-3', ticked.has(u.id) && 'border-accent/40 bg-accent/5')}
              >
                <div className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    className="mt-1.5 size-4 shrink-0 cursor-pointer accent-[var(--accent)]"
                    aria-label={t('{name} 선택').replace('{name}', u.name)}
                    checked={ticked.has(u.id)}
                    onChange={() => tick(u.id)}
                  />
                  <div className="min-w-0 flex-1">{identity(u)}</div>
                </div>
                <div className="flex flex-wrap items-center gap-1 [&>*]:ml-0">{statusBadges(u)}</div>
                <CreditBar user={u} className="w-full" />
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs text-muted">
                    {t('마지막 활동')} <RelTime iso={u.lastActiveAt} />
                  </span>
                  <div className="flex items-center gap-1.5">{rowActions(u)}</div>
                </div>
              </Card>
            ))}
          </div>
        )}
        <Card className={cn('overflow-hidden', phone && 'hidden')}>
          {/* Scroll box inside the card: card keeps `overflow-hidden` for rounded corners. */}
          <div className="overflow-x-auto">
            <table className="w-full text-base" aria-busy={usersLoading || undefined}>
            <thead className="bg-elevated text-xs tracking-wide text-faint uppercase">
              <tr>
                <th scope="col" className="w-10 pl-3">
                  <input
                    type="checkbox"
                    className="size-4 cursor-pointer accent-[var(--accent)]"
                    aria-label={t('이 페이지 모두 선택')}
                    checked={allTicked}
                    disabled={users.length === 0}
                    onChange={() => setTicked(allTicked ? new Set() : new Set(users.map((u) => u.id)))}
                  />
                </th>
                {(
                  [
                    ['name', t('사용자')],
                    ['status', t('상태')],
                    ['credits', t('이번 달 크레딧')],
                    ['last_active', t('마지막 활동')],
                  ] as const
                ).map(([column, label]) => (
                  // Server-sorted pages: a heading flips between the two directions.
                  <SortHeader
                    key={column}
                    columnKey={column}
                    label={label}
                    sort={{ key: sort, dir: order }}
                    onSort={(key) => onSort(key as UserSort)}
                    first={FIRST_ORDER[column]}
                    className="px-3 py-1.5 font-semibold"
                    buttonClassName="tracking-wide uppercase"
                  />
                ))}
                <th scope="col" className="sticky right-0 bg-elevated px-3 py-2.5 text-right font-semibold">
                  {t('관리')}
                </th>
              </tr>
            </thead>
            <tbody>
              {visible.length === 0 && usersLoading &&
                // The table's shape while the first page loads.
                Array.from({ length: 5 }, (_, i) => (
                  <tr key={`skeleton-${i}`} className="border-t border-line" aria-hidden data-testid="users-skeleton">
                    {[2.5, 40, 16, 36, 20, 24].map((w, j) => (
                      <td key={j} className="px-4 py-3.5">
                        <div className="h-3.5 rounded bg-line/60 motion-safe:animate-pulse" style={{ width: j === 0 ? '1rem' : `${w * 2}%` }} />
                      </td>
                    ))}
                  </tr>
                ))}
              {visible.length === 0 && !usersLoading && (
                <tr className="border-t border-line">
                  <td colSpan={6} className="px-4 py-10 text-center text-base text-faint">
                    {usersLoading ? (
                      <Loader2 size={16} className="mx-auto animate-spin" />
                    ) : !usersPage ? (
                      t('사용자를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')
                    ) : (
                      t('조건에 맞는 사용자가 없습니다.')
                    )}
                  </td>
                </tr>
              )}
              {visible.map((u) => (
                <tr key={u.id} className={cn('border-t border-line', ticked.has(u.id) && 'bg-accent/5')}>
                  <td className="w-10 pl-3">
                    <input
                      type="checkbox"
                      className="size-4 cursor-pointer accent-[var(--accent)]"
                      aria-label={t('{name} 선택').replace('{name}', u.name)}
                      checked={ticked.has(u.id)}
                      onChange={() => tick(u.id)}
                    />
                  </td>
                  <td className="max-w-[14rem] px-3 py-3 2xl:max-w-[22rem]">{identity(u)}</td>
                  <td className="px-3 py-3 [&>*]:ml-0 [&>*]:mr-1">{statusBadges(u)}</td>
                  <td className="px-3 py-3">
                    <CreditBar user={u} className="w-28 2xl:w-36" />
                  </td>
                  <td className="px-3 py-3 text-xs whitespace-nowrap text-muted">
                    <RelTime iso={u.lastActiveAt} />
                  </td>
                  {/* Stays in view when the table is wider than the page. */}
                  <td className="sticky right-0 bg-panel px-3 py-3">
                    <div className="flex items-center justify-end gap-1.5">{rowActions(u)}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        </Card>
        {usersPage && usersPage.total > 0 && (
          <Pager
            page={Math.min(page, pages)}
            size={usersPage.limit}
            total={usersPage.total}
            onPage={(next) => update({ page: next })}
            label={t('사용자 목록 페이지')}
            rangeTestId="users-range"
            rangeFormat={t('{first}–{last} / 총 {total}명')}
          />
        )}
        <PipelineApprovals />
        <SkillApprovals />
      </PageBody>

      <UserDetail
        userId={detailId}
        row={users.find((u) => u.id === detailId) ?? null}
        onClose={closeDetail}
        actions={(u) => rowActions(u)}
      />

      <Modal
        open={!!restricting}
        onClose={() => setRestricting(null)}
        title={t('사용 가능한 모델')}
        description={
          restricting
            ? t('{name}님이 사용할 수 있는 모델을 선택하세요. 선택하지 않으면 모든 모델을 사용할 수 있으며, API 키에도 같은 제한이 적용됩니다.').replace('{name}', restricting.name)
            : undefined
        }
        width="max-w-2xl"
        footer={<Button onClick={() => setRestricting(null)}>{t('닫기')}</Button>}
      >
        {restricting && (
          <div className="flex flex-wrap gap-1.5">
            {(catalogue ?? models).map((m) => {
              const on = restricting.allowedModels.includes(m.id)
              return (
                <button
                  key={m.id}
                  onClick={() => {
                    const next = on
                      ? restricting.allowedModels.filter((x) => x !== m.id)
                      : [...restricting.allowedModels, m.id]
                    setRestricting({ ...restricting, allowedModels: next })
                    void setUserModels(restricting.id, next)
                  }}
                  className={cn(
                    'rounded-control border px-2.5 py-1.5 text-base transition-colors',
                    on
                      ? 'border-accent bg-accent-soft text-accent'
                      : 'border-line text-muted hover:bg-elevated',
                  )}
                >
                  {m.label}
                </button>
              )
            })}
          </div>
        )}
      </Modal>

      <Modal
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title={t('계정을 삭제할까요?')}
        description={
          deleting
            ? t('{name}({email}) 계정의 대화·프로젝트·아티팩트·메모리·크레딧 기록이 모두 삭제되고 LiteLLM 키도 폐기됩니다. 되돌릴 수 없습니다.').replace('{name}', deleting.name).replace('{email}', deleting.email)
            : undefined
        }
        footer={
          <>
            <Button onClick={() => setDeleting(null)}>{t('취소')}</Button>
            <Button
              variant="danger"
              onClick={() => {
                const target = deleting
                setDeleting(null)
                if (target) void run(target.id, () => removeUser(target.id, purgeFiles))
              }}
            >
              {t('삭제')}
            </Button>
          </>
        }
      >
        <p className="text-base text-muted">
          {t('일시적으로 접속을 막으려면 계정을 정지하세요. 정지는 되돌릴 수 있고 기록도 남습니다.')}
        </p>
        <label className="mt-3 flex items-start gap-2 text-base">
          <input
            type="checkbox"
            checked={purgeFiles}
            onChange={(e) => setPurgeFiles(e.target.checked)}
            className="mt-1"
          />
          <span>
            {t('올린 파일과 만든 이미지·오디오도 디스크에서 삭제합니다')}
            <span className="block text-xs text-faint">
              {t('선택하지 않으면 파일은 유지되며, 디스크가 차면 오래된 파일부터 자동으로 삭제됩니다.')}
            </span>
          </span>
        </label>
      </Modal>

      {creating && <CreateUserDialog onClose={() => setCreating(false)} onCreated={() => void loadUsers()} />}

      <Modal
        open={!!profile}
        onClose={() => setProfile(null)}
        title={t('정보 수정')}
        description={profile ? `${profile.email}` : undefined}
        footer={<Button onClick={() => setProfile(null)}>{t('닫기')}</Button>}
      >
        {profile && (
          <div className="space-y-4">
            <Field label={t('이름')}>
              <Input value={draftName} onChange={(e) => setDraftName(e.target.value)} aria-label={t('이름')} />
            </Field>
            <Field label={t('이메일')}>
              <Input type="email" value={draftEmail} onChange={(e) => setDraftEmail(e.target.value)} aria-label={t('이메일')} />
            </Field>
            <div className="flex justify-end">
              <Button
                variant="primary"
                size="sm"
                disabled={busy.includes(profile.id) || (!draftName.trim() || draftName.trim() === profile.name) && draftEmail.trim().toLowerCase() === profile.email}
                onClick={() => {
                  const id = profile.id
                  const patch: { name?: string; email?: string } = {}
                  if (draftName.trim() && draftName.trim() !== profile.name) patch.name = draftName.trim()
                  if (draftEmail.trim().toLowerCase() !== profile.email) patch.email = draftEmail.trim()
                  setProfileError(null)
                  void run(id, async () => {
                    try {
                      await updateUser(id, patch)
                      setProfileNote(t('저장했습니다.'))
                      setProfile((current) => current ? { ...current, ...patch } : current)
                    } catch (err) {
                      setProfileError(errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
                    }
                  })
                }}
              >
                {t('저장')}
              </Button>
            </div>
            <div className="border-t border-line pt-4">
              <Field label={t('비밀번호 재설정')} hint={t('새 비밀번호를 설정한 뒤 사용자에게 직접 전달하세요. 저장하면 이 계정은 모든 기기에서 로그아웃되고, 다음에 로그인할 때 비밀번호를 바꿔야 합니다.')}>
                <div className="flex gap-2">
                  <Input
                    value={draftPassword}
                    onChange={(e) => setDraftPassword(e.target.value)}
                    placeholder={t.n('{n}자 이상', passwordMinLength)}
                    aria-label={t('새 비밀번호')}
                    autoComplete="off"
                    className="font-mono"
                  />
                  <Button
                    size="sm"
                    onClick={() => {
                      const alphabet = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789'
                      const bytes = crypto.getRandomValues(new Uint8Array(14))
                      setDraftPassword(Array.from(bytes, (b) => alphabet[b % alphabet.length]).join(''))
                    }}
                  >
                    {t('자동 생성')}
                  </Button>
                  <Button
                    variant="danger"
                    size="sm"
                    disabled={busy.includes(profile.id) || draftPassword.length < passwordMinLength}
                    onClick={() => {
                      const id = profile.id
                      const password = draftPassword
                      setProfileError(null)
                      void run(id, async () => {
                        try {
                          await resetUserPassword(id, password)
                          setProfileNote(t('비밀번호를 변경했습니다. 이 계정은 모든 기기에서 로그아웃되었습니다.'))
                        } catch (err) {
                          setProfileError(errorMessage(err, t('비밀번호를 변경하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
                        }
                      })
                    }}
                  >
                    {t('초기화')}
                  </Button>
                </div>
              </Field>
            </div>
            {profile.googleLinked && (
              <section aria-label={t('Google 로그인')} className="flex items-start gap-3 border-t border-line pt-4">
                <div className="min-w-0 flex-1">
                  <p className="text-base font-medium">{t('Google 로그인')}</p>
                  <p className="text-sm text-muted">{t('사용자의 Google 계정이 새로 발급되었을 때 사용하세요. 연결을 해제하면 이 계정은 모든 기기에서 로그아웃되고, 다음에 Google로 로그인할 때 새 계정이 연결됩니다.')}</p>
                </div>
                <Button
                  variant="danger"
                  size="sm"
                  className="shrink-0"
                  disabled={busy.includes(profile.id)}
                  onClick={() => {
                    const id = profile.id
                    setProfileNote(null)
                    setProfileError(null)
                    void run(id, async () => {
                      try {
                        const { googleLinked } = await adminApi.unlinkGoogle(id)
                        setProfile((current) => current ? { ...current, googleLinked } : current)
                        setProfileNote(t('Google 계정 연결을 해제했습니다. 이 계정은 모든 기기에서 로그아웃되었습니다.'))
                        await loadUsers()
                      } catch (err) {
                        setProfileError(errorMessage(err, t('Google 계정 연결을 해제하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
                      }
                    })
                  }}
                >
                  {t('연결 해제')}
                </Button>
              </section>
            )}
            {profileNote && <p className="text-base text-success">{profileNote}</p>}
            {profileError && <p className="text-base text-danger">{profileError}</p>}
          </div>
        )}
      </Modal>

      <Modal
        open={!!keysFor}
        onClose={() => setKeysFor(null)}
        title={t('키 관리')}
        description={keysFor ? `${keysFor.name} · ${keysFor.email}` : undefined}
        width="max-w-2xl"
        footer={<Button onClick={() => setKeysFor(null)}>{t('닫기')}</Button>}
      >
        {keysFor && (
          <div className="space-y-5">
            <section>
              <h3 className="text-sm font-semibold text-muted">{t('KloudChat 키')}</h3>
              <p className="mt-0.5 text-sm text-faint">{t('이 사용자의 모든 요청은 이 키로 프록시를 거칩니다. 브라우저에는 마지막 네 자리만 표시됩니다.')}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <span className="font-mono text-base">{keys?.kloudchat?.preview ?? keysFor.litellmKeyPreview ?? t('없음')}</span>
                {keys?.kloudchat?.issuedAt && <span className="text-sm text-faint">{t('발급일')} {formatDate(keys.kloudchat.issuedAt)}</span>}
                {!confirmRotate ? (
                  <Button size="sm" disabled={busy.includes(keysFor.id)} onClick={() => setConfirmRotate(true)}>
                    {keys?.kloudchat ? t('재발급') : t('발급')}
                  </Button>
                ) : (
                  <span className="flex items-center gap-1.5 text-sm">
                    <span className="text-danger">{t('기존 키는 즉시 폐기됩니다.')}</span>
                    <Button
                      variant="danger"
                      size="sm"
                      onClick={() => {
                        const id = keysFor.id
                        setConfirmRotate(false)
                        setKeyError(null)
                        void run(id, async () => {
                          try {
                            await rotateLitellmKey(id)
                            const fresh = useStore.getState().users.find((x) => x.id === id)
                            setRotated({ id, preview: fresh?.litellmKeyPreview ?? null })
                            setKeyNote(t('새 키를 발급했습니다.'))
                            await loadKeys(id)
                          } catch (err) {
                            setKeyError(errorMessage(err, t('키를 발급하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
                          }
                        })
                      }}
                    >
                      {t('확인')}
                    </Button>
                    <Button size="sm" onClick={() => setConfirmRotate(false)}>{t('취소')}</Button>
                  </span>
                )}
              </div>
              <Field label={t('교체')} hint={t('이미 발급된 LiteLLM 키를 이 계정에 사용합니다. 프록시에 등록된 키여야 하며, 기존 키는 폐기됩니다.')}>
                <div className="flex gap-2">
                  <Input value={keyDraft} onChange={(e) => setKeyDraft(e.target.value)} placeholder="sk-…" aria-label={t('새로 사용할 키')} autoComplete="off" className="font-mono" />
                  <Button
                    size="sm"
                    disabled={busy.includes(keysFor.id) || keyDraft.trim().length < 8}
                    onClick={() => {
                      const id = keysFor.id
                      const key = keyDraft.trim()
                      setKeyError(null)
                      void run(id, async () => {
                        try {
                          await replaceLitellmKey(id, key)
                          setKeyDraft('')
                          setKeyNote(t('키를 교체했습니다.'))
                          await loadKeys(id)
                        } catch (err) {
                          setKeyError(errorMessage(err, t('키를 교체하지 못했습니다. 프록시에 등록된 키인지 확인하세요.')))
                        }
                      })
                    }}
                  >
                    {t('교체')}
                  </Button>
                </div>
              </Field>
            </section>
            <section>
              <h3 className="text-sm font-semibold text-muted">{t('이 사용자가 발급한 키')}</h3>
              {keys === null ? (
                <p className="mt-2 text-sm text-faint">{t('불러오는 중…')}</p>
              ) : keys.named.length === 0 ? (
                <p className="mt-2 text-sm text-faint">{t('발급한 키가 없습니다.')}</p>
              ) : (
                <ul className="mt-2 divide-y divide-line rounded-card border border-line">
                  {keys.named.map((k) => (
                    <li key={k.id} className="flex items-center gap-3 px-3 py-2 text-base">
                      <span className="min-w-0 flex-1 truncate">{k.name}</span>
                      <span className="font-mono text-sm text-muted">{k.preview}</span>
                      <span className="text-sm text-faint">{t('발급일')} {formatDate(k.createdAt)}</span>
                      <span className="text-sm text-faint">{k.lastUsedAt ? `${t('마지막 사용')} ${relativeTime(k.lastUsedAt)}` : t('사용 기록 없음')}</span>
                      <Button variant="ghost" size="icon" aria-label={t('{name} 키 삭제').replace('{name}', k.name)} title={t('삭제')} className="text-danger hover:bg-danger/10 hover:text-danger" disabled={busy.includes(keysFor.id)} onClick={() => setRevokingKey(k)}>
                        <Trash2 size={14} />
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            {keyNote && <p className="text-base text-success">{keyNote}</p>}
            {keyError && <p className="text-base text-danger">{keyError}</p>}
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={!!promoting}
        onClose={() => setPromoting(null)}
        onConfirm={() => {
          const target = promoting
          setPromoting(null)
          if (!target) return
          const role = target.role === 'admin' ? 'user' : 'admin'
          void run(target.id, async () => {
            try {
              await setUserRole(target.id, role)
            } catch (err) {
              if (!(err instanceof ApiError) || err.detail !== 'last_admin') throw err
              setError(t('마지막 관리자는 해제할 수 없습니다. 다른 사용자를 먼저 관리자로 지정하세요.'))
            }
          })
        }}
        title={(promoting?.role === 'admin'
          ? t('{name}님의 관리자 권한을 해제할까요?')
          : t('{name}님을 관리자로 지정할까요?')
        ).replace('{name}', promoting?.name ?? '')}
        description={
          promoting?.role === 'admin'
            ? t('사용자 관리, 설정, 감사 기록 화면을 더 이상 볼 수 없습니다. 변경 내용은 감사 기록에 남습니다.')
            : t('모든 사용자의 계정·크레딧·키와 서비스 설정을 변경할 수 있습니다. 변경 내용은 감사 기록에 남습니다.')
        }
        confirmLabel={promoting?.role === 'admin' ? t('관리자 해제') : t('관리자로 지정')}
      />
      <ConfirmDialog
        open={!!suspending}
        onClose={() => setSuspending(null)}
        onConfirm={() => {
          const target = suspending
          setSuspending(null)
          if (target) void run(target.id, () => suspendUser(target.id))
        }}
        title={t('{name}님의 계정을 정지할까요?').replace('{name}', suspending?.name ?? '')}
        description={t('즉시 로그아웃되고 키도 사용할 수 없습니다. \'정지 해제\'로 되돌릴 수 있습니다.')}
        confirmLabel={t('정지')}
      />
      <ConfirmDialog
        open={!!revokingKey}
        onClose={() => setRevokingKey(null)}
        onConfirm={() => {
          const target = revokingKey
          const owner = keysFor
          setRevokingKey(null)
          if (!target || !owner) return
          setKeyError(null)
          void run(owner.id, async () => {
            try {
              await adminApi.revokeUserKey(owner.id, target.id)
              setKeyNote(t('\'{name}\' 키를 삭제했습니다.').replace('{name}', target.name))
              await loadKeys(owner.id)
            } catch (err) {
              setKeyError(errorMessage(err, t('키를 삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
            }
          })
        }}
        title={t('\'{name}\' 키를 삭제할까요?').replace('{name}', revokingKey?.name ?? '')}
        description={t('되돌릴 수 없습니다. 이 키를 사용하는 도구나 스크립트는 즉시 작동을 멈춥니다.')}
      />

      <CreditDialog
        // Fresh dialog per person: no carried-over state.
        key={editing?.id ?? 'none'}
        user={editing}
        draft={draftCredits}
        setDraft={setDraftCredits}
        economics={economics}
        onClose={() => setEditing(null)}
        onSave={async (target, credits) => {
          await setUserCredits(target.id, credits)
          setToast({
            text: t('{name}님의 월 크레딧을 {n}{로} 변경했습니다.')
              .replace('{name}', target.name)
              .replace('{n}', credits.toLocaleString())
              .replace('{로}', lang === 'ko' ? directionParticle(credits) : ''),
          })
          setEditing(null)
        }}
      />
    </>
  )
}

/** Mirrors the API's `budget_usd`. */
function proxyBudget(credits: number, economics: { perUsd: number; budgetHeadroom: number }) {
  return `$${(Math.ceil((credits / economics.perUsd) * (1 + economics.budgetHeadroom) * 100) / 100).toFixed(2)}`
}

/** Server maximum (`SetCreditsRequest`). */
const CREDIT_MAX = 100_000_000

/** 로 after a vowel or ㄹ (1·2·4·5·7·8·9), else 으로. */
function directionParticle(n: number): string {
  const last = String(n).slice(-1)
  return last === '0' || last === '3' || last === '6' ? '으로' : '로'
}

/** 월 크레딧: checked before send, open until the server takes it; 0 confirms (no model use until refill). */
function CreditDialog({
  user,
  draft,
  setDraft,
  economics,
  onClose,
  onSave,
}: {
  user: User | null
  draft: string
  setDraft: (value: string) => void
  economics: { perUsd: number; budgetHeadroom: number }
  onClose: () => void
  onSave: (user: User, credits: number) => Promise<void>
}) {
  const t = useT()
  const [saving, setSaving] = useState(false)
  const [invalid, setInvalid] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const [confirmZero, setConfirmZero] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  // 「2,000,000」 as listed is taken as is.
  const trimmed = draft.trim().replace(/,/g, '')
  const parsed = /^\d+$/.test(trimmed) ? Number(trimmed) : NaN
  const valid = Number.isSafeInteger(parsed) && parsed <= CREDIT_MAX

  const save = async () => {
    if (!user || saving) return
    if (!valid) {
      setInvalid(true)
      inputRef.current?.focus()
      return
    }
    if (parsed === 0 && user.monthlyCredits !== 0 && !confirmZero) {
      setConfirmZero(true)
      return
    }
    setSaving(true)
    setFailed(null)
    try {
      await onSave(user, parsed)
    } catch (err) {
      setFailed(errorMessage(err, t('월 크레딧을 변경하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={!!user}
      onClose={onClose}
      title={t('월 크레딧 한도')}
      description={
        user ? `${user.name} · ${t('매달 1일에 이 크레딧으로 다시 채워집니다. 남은 크레딧은 이월되지 않습니다.')}` : undefined
      }
      footer={
        <>
          <Button onClick={onClose}>{t('취소')}</Button>
          <Button variant="primary" aria-busy={saving || undefined} onClick={() => void save()}>
            {saving ? (
              <>
                <Loader2 size={14} className="animate-spin" aria-hidden />
                {t('저장 중…')}
              </>
            ) : confirmZero ? (
              t('0으로 저장')
            ) : (
              t('저장')
            )}
          </Button>
        </>
      }
    >
      <form
        className="space-y-4"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          void save()
        }}
      >
        <Field label={t('프리셋')}>
          <div className="flex flex-wrap gap-1.5">
            {PLANS.map((p) => (
              <button
                key={p.label}
                type="button"
                aria-pressed={parsed === p.credits}
                onClick={() => {
                  setDraft(String(p.credits))
                  setInvalid(false)
                  setConfirmZero(false)
                }}
                className={cn(
                  'rounded-control border px-2.5 py-1.5 text-base transition-colors',
                  parsed === p.credits
                    ? 'border-accent bg-accent-soft text-accent'
                    : 'border-line text-muted hover:bg-elevated',
                )}
              >
                {t(p.label)}
                <span className="ml-1.5 text-xs text-faint">{p.credits.toLocaleString()}</span>
              </button>
            ))}
          </div>
        </Field>
        <Field
          label={t('월 크레딧')}
          hint={
            valid
              ? t.n('{n} 크레딧 · 0~100,000,000 · 이번 달 사용량은 유지됩니다.', parsed)
              : t('0~100,000,000 크레딧 · 이번 달 사용량은 유지됩니다.')
          }
          error={invalid ? t('0~100,000,000 사이의 정수를 입력하세요.') : null}
        >
          <Input
            ref={inputRef}
            inputMode="numeric"
            autoComplete="off"
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value)
              setInvalid(false)
              setConfirmZero(false)
              setFailed(null)
            }}
          />
        </Field>
        {confirmZero && (
          <p role="alert" className="rounded-control border border-warn/30 bg-warn/5 px-3 py-2 text-base text-warn">
            {t('0으로 설정하면 월 크레딧을 다시 늘릴 때까지 유료 모델을 사용할 수 없습니다. 무료 내부 모델은 계속 사용할 수 있습니다.')}
          </p>
        )}
        {failed && (
          <p role="alert" className="text-base text-danger">
            {failed}
          </p>
        )}
        {user && (
          <div className="space-y-1.5 rounded-control border border-line bg-elevated px-3 py-2.5 text-base text-muted">
            <p>
              {t.n('현재 주기 사용량 {n} 크레딧', user.creditsUsed)}
              {user.cycleResetsAt && ` · ${t('{date} 리필').replace('{date}', formatDate(user.cycleResetsAt))}`}
            </p>
            {/* The proxy copy sits above the real limit as a backstop. */}
            {/* Only for a value that would be saved: no 「$0.00」 for an empty or bad entry. */}
            {valid && (
              <p className="text-xs text-faint" data-testid="credit-proxy-budget">
                {t('LiteLLM 한도도 {limit} 기준으로 설정됩니다(여유분 {pct}%).')
                  .replace('{limit}', proxyBudget(parsed, economics))
                  .replace('{pct}', String(Math.round(economics.budgetHeadroom * 100)))}
              </p>
            )}
          </div>
        )}
      </form>
    </Modal>
  )
}
