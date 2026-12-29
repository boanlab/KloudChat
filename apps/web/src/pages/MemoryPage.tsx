import { Brain, Pin, Plus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { PageFrame } from '@/components/layout/AppShell'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  LoadingState,
  ReloadNotice,
  PageHeader,
  Tabs,
} from '@/components/ui'
import { MemoryEditor, emptyMemory, memoryTypeTone, otherScope } from '@/components/memory/MemoryEditor'
import { memoryTypeLabel } from '@/lib/memoryTypes'
import { cn, formatDateTime, matchesQuery, relativeTime } from '@/lib/utils'
import { ListSearch, NoMatch } from '@/components/ui/ListSearch'
import { ListPager } from '@/components/ui/ListPager'
import { pageOf, usePaging } from '@/lib/usePaging'
import { useStore } from '@/store/useStore'
import type { MemoryEntry, MemoryType } from '@/types'
import { useT } from '@/lib/useT'

export function MemoryPage({ embedded = false }: { embedded?: boolean } = {}) {
  const t = useT()
  const { memories, projects, deleteMemory, togglePinMemory, loadWorkspace, ensureWorkspace, workspaceLoading, workspaceFailed } =
    useStore()

  useEffect(() => {
    void ensureWorkspace()
  }, [ensureWorkspace])
  const [filter, setFilter] = useState<MemoryType | 'all'>('all')
  const [draft, setDraft] = useState<MemoryEntry | null>(null)
  const [confirming, setConfirming] = useState<MemoryEntry | null>(null)

  const [query, setQuery] = useState('')
  const visible = memories
    .filter((m) => filter === 'all' || m.type === filter)
    .filter((m) => matchesQuery(query, m.name, m.description, m.body))
  const ordered = [...visible].sort((a, b) => Number(b.pinned) - Number(a.pinned))
  const paging = usePaging(ordered.length, [filter, query])
  const sorted = pageOf(ordered, paging)

  return (
    <>
      <PageFrame title={t('메모리')} embedded={embedded}>
        <PageHeader
          embedded={embedded}
          title={t('메모리')}
          description={t('고정한 메모리와 최근 메모리를 최대 40개까지 챗 답변에 참고합니다.')}
          action={
            <Button variant="primary" onClick={() => setDraft(emptyMemory())}>
              <Plus size={16} />
          {t('새 메모리')}
            </Button>
          }
        />

        <Tabs<MemoryType | 'all'>
          value={filter}
          onChange={setFilter}
          tabs={[
            { id: 'all', label: t('전체'), count: memories.length },
            { id: 'user', label: t(memoryTypeLabel.user) },
            { id: 'feedback', label: t(memoryTypeLabel.feedback) },
            { id: 'project', label: t(memoryTypeLabel.project) },
            { id: 'reference', label: t(memoryTypeLabel.reference) },
          ]}
        />

        {workspaceFailed && <ReloadNotice onRetry={() => void loadWorkspace()} />}

        {memories.length > 0 && (
          <ListSearch value={query} onChange={setQuery} label={t('메모리 검색')} className="mt-4" />
        )}

        <div className="space-y-2 pt-4">
          {workspaceLoading && memories.length === 0 && <LoadingState />}
          {!workspaceLoading && sorted.length === 0 && query.trim() && <NoMatch />}
          {!workspaceLoading && sorted.length === 0 && !query.trim() && (
            <EmptyState
              icon={<Brain size={18} />}
              title={t('저장된 메모리가 없습니다')}
              description={t('자주 설명하는 내용을 저장해 두면 매번 다시 말하지 않아도 됩니다.')}
              action={
                <Button variant="primary" onClick={() => setDraft(emptyMemory())}>
                  <Plus size={16} />
                  {t('첫 메모리 만들기')}
                </Button>
              }
            />
          )}
          {sorted.map((m) => {
            const project = projects.find((p) => p.id === m.scope)
            return (
              <Card key={m.id} className="p-4">
                <div className="flex items-start gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        onClick={() => setDraft(m)}
                        title={t('이 메모리 열기')}
                        className="-my-2 py-2 font-mono text-sm text-accent hover:underline"
                      >
                        {m.name}
                      </button>
                      <Badge tone={memoryTypeTone[m.type]}>{t(memoryTypeLabel[m.type])}</Badge>
                      {project && <Badge>{project.emoji} {project.name}</Badge>}
                      {!project && m.scope !== 'global' && !workspaceLoading && !workspaceFailed && (
                        <Badge tone={m.scope === 'deleted' ? 'warn' : undefined}>{t(otherScope(m.scope))}</Badge>
                      )}
                      {m.pinned && (
                        <Badge tone="accent">
                          <Pin size={10} />
                          {t('고정')}
                        </Badge>
                      )}
                    </div>
                    <p className="mt-1.5 text-base">{m.description}</p>
                    <p className="mt-1.5 line-clamp-2 text-sm whitespace-pre-line text-muted">
                      {m.body}
                    </p>
                    {m.links.length > 0 && (
                      <p className="mt-1.5 flex flex-wrap gap-1.5 text-xs text-faint">
                        {m.links.map((l) => (
                          <span key={l} className="font-mono">
                            [[{l}]]
                          </span>
                        ))}
                      </p>
                    )}
                    <p className="mt-2 text-xs text-faint" title={formatDateTime(m.updatedAt)}>
                      {t('{when} 수정').replace('{when}', relativeTime(m.updatedAt))}
                    </p>
                  </div>
                  <div className="flex shrink-0 gap-0.5">
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('{name} 고정').replace('{name}', m.name)}
                      title={t('고정한 메모리는 모든 챗 대화에 먼저 적용됩니다')}
                      className={cn(m.pinned && 'text-accent')}
                      onClick={() => togglePinMemory(m.id)}
                    >
                      <Pin size={14} />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('{name} 삭제').replace('{name}', m.name)}
                      title={t('이 메모리 삭제')}
                      onClick={() => setConfirming(m)}
                    >
                      <Trash2 size={14} />
                    </Button>
                  </div>
                </div>
              </Card>
            )
          })}
        </div>
        <ListPager paging={paging} total={ordered.length} label={t('메모리 페이지')} />
      </PageFrame>

      <ConfirmDialog
        open={!!confirming}
        onClose={() => setConfirming(null)}
        onConfirm={() => confirming && deleteMemory(confirming.id)}
        title={t('{name} 삭제').replace('{name}', confirming?.name ?? '')}
        description={t('삭제 후 몇 초 동안 실행을 취소할 수 있습니다.')}
      />

      <MemoryEditor draft={draft} onDraft={setDraft} onClose={() => setDraft(null)} />
    </>
  )
}
