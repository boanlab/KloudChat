import { Plus } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, Dropdown, MenuItem, MenuLabel } from '@/components/ui'
import { historyApi, searchApi } from '@/lib/api'
import { kindMeta } from '@/lib/kinds'
import { useT } from '@/lib/useT'
import { relativeTime } from '@/lib/utils'
import { useStore } from '@/store/useStore'
import type { SessionKind } from '@/types'

type Row = { id: string; kind: SessionKind; title: string; updatedAt: string }

/** 「대화 추가」: any past conversation, newest first or searched on the server. */
export function BringSession({ projectId }: { projectId: string }) {
  const t = useT()
  const moveSessionToProject = useStore((s) => s.moveSessionToProject)
  const loadProjectSessions = useStore((s) => s.loadProjectSessions)
  const setNotice = useStore((s) => s.setNotice)
  const inside = useStore((s) => s.sessions)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState<Row[] | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    const q = query.trim()
    const timer = setTimeout(() => {
      const work: Promise<Row[]> = q
        ? searchApi.query(q, { scope: 'sessions', limit: 50, signal: controller.signal }).then((r) => r.sessions)
        : historyApi.page(1, 50, controller.signal).then((r) => r.items)
      work
        .then((found) => { setRows(found); setFailed(false) })
        .catch(() => { if (!controller.signal.aborted) setFailed(true) })
    }, q ? 250 : 0)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [open, query])

  const here = new Set(inside.filter((c) => c.projectId === projectId).map((c) => c.id))
  const shown = rows?.filter((c) => !here.has(c.id))
  return (
    <Dropdown
      align="right"
      className="max-h-96 w-[min(24rem,calc(100vw-2rem))]"
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) setQuery('')
      }}
      trigger={() => (
        <Button size="sm">
          <Plus size={14} />
          {t('대화 추가')}
        </Button>
      )}
    >
      <MenuLabel>{t('옮길 대화 선택')}</MenuLabel>
      <div className="px-1.5 pb-1.5">
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            // the menu's own arrows and type-ahead stay out of the box
            if (e.key !== 'Escape' && e.key !== 'ArrowDown' && e.key !== 'Tab') e.stopPropagation()
          }}
          placeholder={t('제목이나 내용으로 검색')}
          aria-label={t('옮길 대화 검색')}
          className="h-9 w-full rounded-control border border-line bg-panel px-2.5 text-base outline-none focus:border-accent"
        />
      </div>
      {failed && <p role="alert" className="px-2.5 py-2 text-base text-danger">{t('대화를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')}</p>}
      {!failed && !shown && <p className="px-2.5 py-2 text-base text-faint">{t('불러오는 중…')}</p>}
      {!failed && shown?.length === 0 && <p className="px-2.5 py-2 text-base text-faint">{t('대화가 없습니다.')}</p>}
      {!failed && shown?.map((c) => {
        const meta = kindMeta[c.kind]
        const KindIcon = meta.icon
        return (
          <MenuItem
            key={c.id}
            icon={<KindIcon size={14} style={{ color: meta.color }} />}
            hint={relativeTime(c.updatedAt)}
            onClick={() =>
              void moveSessionToProject(c.id, projectId)
                .then(() => loadProjectSessions(projectId))
                .catch(() => setNotice(t('대화를 옮기지 못했습니다. 잠시 뒤 다시 시도하세요.')))
            }
          >
            {c.title || t('제목 없음')}
          </MenuItem>
        )
      })}
    </Dropdown>
  )
}
