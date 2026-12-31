import { Megaphone, Pencil, Plus, Trash2, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import { PageBody } from '@/components/layout/AppShell'
import { TopBar } from '@/components/layout/TopBar'
import { Badge, Button, ConfirmDialog, EmptyState, Field, Input, Modal, PageHeader, ReloadNotice, Textarea } from '@/components/ui'
import { ListPager } from '@/components/ui/ListPager'
import { ListSkeleton } from '@/components/ui/Skeleton'
import { announcementIn, useAnnouncements, type AnnouncementDraft, type AnnouncementRow } from '@/lib/announcements'
import { announcementsApi, errorMessage } from '@/lib/api'
import { formatDay } from '@/lib/legal'
import { useMarkUnsaved } from '@/lib/unsaved'
import { useServerPages } from '@/lib/useServerPages'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'

const STATE = { scheduled: '게시 예정', showing: '게시 중', over: '기간 종료' } as const
const TONE = { scheduled: 'accent', showing: 'success', over: 'neutral' } as const

const EMPTY: AnnouncementDraft = {
  titleKo: '', titleEn: '', bodyKo: '', bodyEn: '', important: false, onLogin: false, startsOn: null, endsOn: null,
}

function Editor({ row, onClose, onSaved }: { row: AnnouncementRow | null; onClose: () => void; onSaved: () => void }) {
  const t = useT()
  const [draft, setDraft] = useState<AnnouncementDraft>(row ?? EMPTY)
  const [dirty, setDirty] = useState(false)
  const [english, setEnglish] = useState(Boolean(row?.titleEn || row?.bodyEn))
  const [missing, setMissing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [leaving, setLeaving] = useState(false)
  const close = () => (dirty ? setLeaving(true) : onClose())
  useMarkUnsaved('admin.announcement', dirty)
  const edit = (patch: Partial<AnnouncementDraft>) => {
    setDirty(true)
    setError(null)
    setDraft((d) => ({ ...d, ...patch }))
  }
  const save = async () => {
    if (!draft.titleKo.trim()) return setMissing(true)
    setBusy(true)
    try {
      await announcementsApi.save(row?.id ?? null, draft)
      setDirty(false)
      onSaved()
    } catch (err) {
      setError(errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
      setBusy(false)
    }
  }
  return (
    <>
    <Modal
      open
      onClose={close}
      title={row ? t('공지 수정') : t('새 공지')}
      width="max-w-2xl"
      footer={
        <div className="flex justify-end gap-2">
          <Button onClick={close}>{t('취소')}</Button>
          <Button variant="primary" disabled={busy} onClick={() => void save()}>{row ? t('저장') : t('게시')}</Button>
        </div>
      }
    >
      <div className="space-y-4">
        <Field label={t('제목')} required error={missing ? t('제목을 입력하세요.') : null}>
          <Input value={draft.titleKo} maxLength={120} onChange={(e) => {
            setMissing(false)
            edit({ titleKo: e.target.value })
          }} />
        </Field>
        <Field label={t('내용')} hint={t('링크는 [글자](주소), 목록은 - 로 작성합니다(Markdown).')}>
          <Textarea rows={6} value={draft.bodyKo} maxLength={20_000} onChange={(e) => edit({ bodyKo: e.target.value })} />
        </Field>
        {english ? (
          <>
            <Field label={t('영어 제목')} hint={t('비워 두면 영어 화면에도 한국어로 표시됩니다.')}>
              <Input value={draft.titleEn} maxLength={200} onChange={(e) => edit({ titleEn: e.target.value })} />
            </Field>
            <Field label={t('영어 내용')}>
              <Textarea rows={4} value={draft.bodyEn} maxLength={20_000} onChange={(e) => edit({ bodyEn: e.target.value })} />
            </Field>
          </>
        ) : (
          <Button size="sm" variant="ghost" onClick={() => setEnglish(true)}>
            <Plus size={14} />
            {t('영어 추가')}
          </Button>
        )}
        <div className="space-y-2">
          {([
            { key: 'important', label: '중요 공지', note: '모든 화면 위에 표시합니다. 사용자가 닫으면 다시 표시되지 않습니다.' },
            { key: 'onLogin', label: '로그인 화면에도 표시', note: '로그인하지 않은 사람도 제목과 내용을 볼 수 있습니다.' },
          ] as const).map(({ key, label, note }) => (
            <label key={key} className="flex cursor-pointer items-start gap-2.5">
              <input
                type="checkbox"
                checked={draft[key]}
                onChange={(e) => edit({ [key]: e.target.checked })}
                className="mt-1 size-4 shrink-0 accent-[var(--accent)]"
              />
              <span>
                <span className="text-base font-medium">{t(label)}</span>
                <span className="block text-sm text-muted">{t(note)}</span>
              </span>
            </label>
          ))}
        </div>
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <Field label={t('시작일')} hint={t('비워 두면 바로 게시합니다.')}>
            <Input type="date" value={draft.startsOn ?? ''} onChange={(e) => edit({ startsOn: e.target.value || null })} />
          </Field>
          <Field label={t('종료일')} hint={t('이날까지 화면 위와 로그인 화면에 표시합니다. 이후에도 공지사항 목록에는 남습니다.')}>
            <Input type="date" value={draft.endsOn ?? ''} onChange={(e) => edit({ endsOn: e.target.value || null })} />
          </Field>
        </div>
        {error && (
          <p role="alert" className="flex items-start gap-1.5 text-base text-danger">
            <TriangleAlert size={14} className="mt-1 shrink-0" />
            {error}
          </p>
        )}
      </div>
    </Modal>
    <ConfirmDialog
      open={leaving}
      onClose={() => setLeaving(false)}
      onConfirm={onClose}
      title={t('작성 중인 공지를 닫을까요?')}
      description={t('저장하지 않은 내용은 사라집니다.')}
      confirmLabel={t('닫기')}
    />
    </>
  )
}

/** 관리자 › 공지사항 관리. */
export function AdminAnnouncementsPage() {
  const t = useT()
  const lang = useStore((s) => s.lang)
  const refresh = useAnnouncements((s) => s.load)
  const [editing, setEditing] = useState<AnnouncementRow | 'new' | null>(null)
  const [removing, setRemoving] = useState<AnnouncementRow | null>(null)
  const [error, setError] = useState<string | null>(null)
  const list = useServerPages<AnnouncementRow>({
    keys: [],
    fetch: (offset, limit) => announcementsApi.all(offset, limit),
  })
  const changed = () => {
    void list.load(true)
    void refresh()
  }
  const remove = async (row: AnnouncementRow) => {
    setRemoving(null)
    setError(null)
    try {
      await announcementsApi.remove(row.id)
      changed()
    } catch (err) {
      setError(errorMessage(err, t('삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    }
  }

  return (
    <>
      <TopBar left={<span className="text-base font-medium">{t('공지사항 관리')}</span>} />
      <PageBody>
        <PageHeader
          title={t('공지사항 관리')}
          description={t('점검, 새 기능, 약관 개정 등 모든 사용자에게 알릴 내용을 게시합니다.')}
          action={
            <Button variant="primary" onClick={() => setEditing('new')}>
              <Plus size={14} />
              {t('새 공지')}
            </Button>
          }
        />
        {error && <p role="alert" className="mb-3 text-base text-danger">{error}</p>}
        {list.failed ? (
          <ReloadNotice onRetry={() => void list.load()} />
        ) : list.loading ? (
          <ListSkeleton />
        ) : list.rows.length === 0 ? (
          <EmptyState icon={<Megaphone size={18} />} title={t('공지사항이 없습니다')} />
        ) : (
          <>
            <ul className="divide-y divide-line rounded-card border border-line bg-panel">
              {list.rows.map((row) => {
                const { title } = announcementIn(lang, row)
                return (
                  <li key={row.id} className="flex items-start gap-2 px-4 py-3">
                    <div className="min-w-0 flex-1">
                      <p className="text-base font-medium">{title}</p>
                      <p className="mt-1 flex flex-wrap items-center gap-1.5 text-sm text-muted">
                        <Badge tone={TONE[row.state]}>{t(STATE[row.state])}</Badge>
                        {row.important && <Badge tone="warn">{t('중요')}</Badge>}
                        {row.onLogin && <Badge>{t('로그인 화면')}</Badge>}
                        <span>{formatDay(row.startsOn)}{row.endsOn && ` – ${formatDay(row.endsOn)}`}</span>
                      </p>
                    </div>
                    <Button size="sm" variant="ghost" aria-label={t('{name} 수정').replace('{name}', title)} onClick={() => setEditing(row)}>
                      <Pencil size={14} />
                    </Button>
                    <Button size="sm" variant="ghost" aria-label={t('{name} 삭제').replace('{name}', title)} onClick={() => setRemoving(row)}>
                      <Trash2 size={14} />
                    </Button>
                  </li>
                )
              })}
            </ul>
            <ListPager paging={list.paging} total={list.total} label={t('공지사항 페이지')} />
          </>
        )}
      </PageBody>
      {editing && (
        <Editor
          key={editing === 'new' ? 'new' : editing.id}
          row={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            changed()
          }}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        onClose={() => setRemoving(null)}
        onConfirm={() => removing && void remove(removing)}
        title={t('이 공지를 삭제할까요?')}
        description={t('사용자의 공지사항 목록에서도 사라지며 되돌릴 수 없습니다.')}
        confirmLabel={t('삭제')}
      />
    </>
  )
}
