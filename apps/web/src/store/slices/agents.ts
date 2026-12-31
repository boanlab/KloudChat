import { agentsApi, errorMessage } from '@/lib/api'
import { holdDelete, nameOf } from '@/store/deletes'
import { goneRows, touchWorkspace } from '@/store/loads'
import { toAgent } from '@/store/rows'
import { tr } from '@/store/state'
import type { State, StoreGet, StoreSet } from '@/store/state'

export const agentsSlice = (set: StoreSet, get: StoreGet) => ({
  agents: [],
  installAgent: async (a) => {
    touchWorkspace()
    // The server copies the agent and its shared skills; the author's knowledge files stay behind.
    const row = await agentsApi.install(a.id)
    const copy = toAgent(row)
    set((s) => ({
      agents: s.agents.some((x) => x.id === copy.id)
        ? s.agents.map((x) => (x.id === copy.id ? copy : x))
        : [copy, ...s.agents],
    }))
    await get().loadWorkspace()
  },
  upsertAgent: async (a, process) => {
    touchWorkspace()
    const payload = {
      name: a.name,
      slug: a.slug,
      description: a.description,
      model: a.model,
      systemPrompt: a.systemPrompt,
      tools: a.tools,
      skillIds: a.skillIds,
      activeSkillIds: a.activeSkillIds,
      kinds: a.kinds,
      surface: a.surface,
      docFormat: a.docFormat,
      designBrief: a.designBrief ?? '',
      ...(a.formFiles ? { formFiles: a.formFiles } : {}),
      guide: a.guide,
      contact: (a.contact ?? '').trim(),
      starters: a.starters.map((x) => x.trim()).filter(Boolean),
      shareMode: a.shareMode,
      shareKnowledge: a.shareKnowledge,
      temperature: a.temperature,
      outputLanguage: a.outputLanguage ?? 'auto',
      webSearchDefault: a.webSearchDefault ?? 'auto',
      useMemory: a.useMemory ?? true,
      color: a.color,
      enabled: a.enabled,
      visibility: a.visibility,
      // Only once the form holds a list: null keeps asking what the base asks.
      ...(a.gapQuestions !== undefined ? { gapQuestions: a.gapQuestions } : {}),
      // Its own 진행 과정 설정, or null to follow its template's.
      ...(a.processSettings !== undefined ? { processSettings: a.processSettings } : {}),
    }
    const exists = get().agents.some((x) => x.id === a.id)
    const row = exists
      ? await agentsApi.update(a.id, payload)
      : await agentsApi.create(process ? { ...payload, process } : payload)
    const saved = toAgent(row)
    set((s) => ({
      agents: exists
        ? s.agents.map((x) => (x.id === a.id ? saved : x))
        : [saved, ...s.agents],
    }))
    return saved
  },
  deleteAgent: async (id) => {
    touchWorkspace()
    const removed = get().agents.find((x) => x.id === id)
    if (removed) goneRows.add(id)
    set((s) => ({ agents: s.agents.filter((a) => a.id !== id) }))
    if (!removed) return
    const restore = () => {
      goneRows.delete(id)
      set((s) => ({
        agents: s.agents.some((x) => x.id === id) ? s.agents : [removed, ...s.agents],
        pendingDelete: null,
      }))
    }
    await holdDelete(set, get, {
      label: nameOf(removed),
      restore,
      commit: () =>
        agentsApi.remove(id).catch((err: unknown) => {
          goneRows.delete(id)
          set({ notice: errorMessage(err, tr('삭제하지 못했습니다: {name}').replace('{name}', nameOf(removed))) })
          return get().loadWorkspace()
        }),
    })
  },
}) satisfies Partial<State>
