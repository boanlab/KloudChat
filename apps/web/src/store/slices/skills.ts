import { errorMessage, skillsApi } from '@/lib/api'
import type { Skill } from '@/types'
import { holdDelete, nameOf } from '@/store/deletes'
import { goneRows, touchWorkspace } from '@/store/loads'
import { toSkill, toStoreSkill } from '@/store/rows'
import { tr } from '@/store/state'
import type { State, StoreGet, StoreSet } from '@/store/state'

export const skillsSlice = (set: StoreSet, get: StoreGet) => ({
  skills: [],
  skillStore: [],
  skillStoreLoading: false,
  skillStoreLoaded: false,
  toggleSkill: async (id) => {
    touchWorkspace()
    set((s) => ({
      skills: s.skills.map((sk) => (sk.id === id ? { ...sk, enabled: !sk.enabled } : sk)),
    }))
    try {
      const row = await skillsApi.toggle(id)
      set((s) => ({ skills: s.skills.map((sk) => (sk.id === id ? toSkill(row) : sk)) }))
    } catch (err) {
      set((s) => ({
        skills: s.skills.map((sk) => (sk.id === id ? { ...sk, enabled: !sk.enabled } : sk)),
        notice: errorMessage(err, tr('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')),
      }))
    }
  },
  upsertSkill: async (skill) => {
    touchWorkspace()
    const payload = {
      name: skill.name,
      description: skill.description,
      whenToUse: skill.whenToUse,
      body: (skill as Skill & { body?: string }).body ?? '',
      kinds: skill.kinds,
      requiredTools: skill.requiredTools,
      enabled: skill.enabled,
      visibility: skill.visibility,
      // Only what the form changed: a shipped copy's package fields stay unstored.
      ...(skill.server ? { server: skill.server } : {}),
    }
    const exists = get().skills.some((s) => s.id === skill.id)
    const row = exists ? await skillsApi.update(skill.id, payload) : await skillsApi.create(payload)
    const saved = toSkill(row)
    set((s) => ({
      skills: exists
        ? s.skills.map((x) => (x.id === skill.id ? saved : x))
        : [saved, ...s.skills],
    }))
    return saved
  },
  loadSkillStore: async () => {
    set({ skillStoreLoading: true })
    const rows = await skillsApi.store().catch(() => null)
    set((st) => ({
      skillStore: rows ? rows.map(toStoreSkill) : st.skillStore,
      skillStoreLoading: false,
      skillStoreLoaded: true,
    }))
  },
  installSkill: async (id) => {
    touchWorkspace()
    const row = await skillsApi.install(id)
    const copy = toSkill(row)
    set((st) => ({
      // Install is idempotent server-side; a double press returns the held copy.
      skills: st.skills.some((x) => x.id === copy.id)
        ? st.skills.map((x) => (x.id === copy.id ? copy : x))
        : [copy, ...st.skills],
      skillStore: st.skillStore.map((x) => (x.id === id ? { ...x, installed: true } : x)),
    }))
  },
  deleteSkill: async (id) => {
    touchWorkspace()
    const removed = get().skills.find((x) => x.id === id)
    if (removed) goneRows.add(id)
    set((s) => ({ skills: s.skills.filter((sk) => sk.id !== id) }))
    if (!removed) return
    const restore = () => {
      goneRows.delete(id)
      set((s) => ({
        skills: s.skills.some((x) => x.id === id) ? s.skills : [removed, ...s.skills],
        pendingDelete: null,
      }))
    }
    await holdDelete(set, get, {
      label: nameOf(removed),
      restore,
      commit: () =>
        skillsApi.remove(id).catch((err: unknown) => {
          goneRows.delete(id)
          set({ notice: errorMessage(err, tr('삭제하지 못했습니다: {name}').replace('{name}', nameOf(removed))) })
          return get().loadWorkspace()
        }),
    })
  },
}) satisfies Partial<State>
