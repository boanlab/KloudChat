import { errorMessage, memoryApi } from '@/lib/api'
import { holdDelete, nameOf } from '@/store/deletes'
import { goneRows, touchWorkspace } from '@/store/loads'
import { toMemory } from '@/store/rows'
import { tr } from '@/store/state'
import type { State, StoreGet, StoreSet } from '@/store/state'

export const memoriesSlice = (set: StoreSet, get: StoreGet) => ({
  memories: [],
  upsertMemory: async (m) => {
    touchWorkspace()
    const payload = {
      name: m.name,
      description: m.description,
      type: m.type,
      body: m.body,
      scope: m.scope,
      links: m.links,
      pinned: m.pinned,
    }
    const exists = get().memories.some((x) => x.id === m.id)
    const row = exists ? await memoryApi.update(m.id, payload) : await memoryApi.create(payload)
    set((s) => ({
      memories: exists
        ? s.memories.map((x) => (x.id === m.id ? toMemory(row) : x))
        : [toMemory(row), ...s.memories],
    }))
  },
  deleteMemory: async (id) => {
    touchWorkspace()
    const removed = get().memories.find((x) => x.id === id)
    if (removed) goneRows.add(id)
    set((s) => ({ memories: s.memories.filter((m) => m.id !== id) }))
    if (!removed) return
    const restore = () => {
      goneRows.delete(id)
      set((s) => ({
        memories: s.memories.some((x) => x.id === id) ? s.memories : [removed, ...s.memories],
        pendingDelete: null,
      }))
    }
    await holdDelete(set, get, {
      label: nameOf(removed),
      restore,
      commit: () =>
        memoryApi.remove(id).catch((err: unknown) => {
          goneRows.delete(id)
          set({ notice: errorMessage(err, tr('삭제하지 못했습니다: {name}').replace('{name}', nameOf(removed))) })
          return get().loadWorkspace()
        }),
    })
  },
  togglePinMemory: async (id) => {
    touchWorkspace()
    set((s) => ({
      memories: s.memories.map((m) => (m.id === id ? { ...m, pinned: !m.pinned } : m)),
    }))
    try {
      const row = await memoryApi.pin(id)
      set((s) => ({ memories: s.memories.map((m) => (m.id === id ? toMemory(row) : m)) }))
    } catch (err) {
      set((s) => ({
        memories: s.memories.map((m) => (m.id === id ? { ...m, pinned: !m.pinned } : m)),
        notice: errorMessage(err, tr('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')),
      }))
    }
  },
}) satisfies Partial<State>
