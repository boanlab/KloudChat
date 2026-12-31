import {
  agentsApi,
  connectorsApi,
  designTemplatesApi,
  memoryApi,
  projectsApi,
  skillsApi,
  toolsApi,
} from '@/lib/api'
import { WORKSPACE_FRESH_MS, loads, notGone } from '@/store/loads'
import { shownProject, toAgent, toConnector, toMemory, toSkill } from '@/store/rows'
import type { State, StoreGet, StoreSet } from '@/store/state'

export const workspaceSlice = (set: StoreSet, get: StoreGet) => ({
  workspaceLoading: true,
  workspaceFailed: false,
  designTemplates: [],
  availableTools: [],
  loadWorkspace: () => {
    if (loads.workspaceLoad) {
      // One load in flight at a time; a second request queues behind it.
      loads.workspaceAgain ??= loads.workspaceLoad.then(() => {
        loads.workspaceAgain = null
        return get().loadWorkspace()
      })
      return loads.workspaceAgain
    }
    /** A partial failure still renders the rest. */
    const fetchWorkspace = async () => {
      const epoch = ++loads.workspaceEpoch
      // Artifacts load through their own (deduplicated) action.
      void get().loadArtifacts({})
      // Each list is shown as soon as it arrives, so a slow one holds back no other.
      const fresh = () => epoch === loads.workspaceEpoch
      const each = <T,>(load: Promise<T>, apply: (value: T) => Partial<State>) =>
        load.then((value) => {
          if (fresh()) set(apply(value))
        })
      const results = await Promise.allSettled([
        each(agentsApi.list(), (rows) => ({ agents: notGone(rows).map(toAgent) })),
        each(projectsApi.list(), (rows) => ({ projects: rows.map(shownProject) })),
        each(skillsApi.list(), (rows) => ({ skills: notGone(rows).map(toSkill) })),
        each(designTemplatesApi.list(), (rows) => ({ designTemplates: rows })),
        each(memoryApi.list(), (rows) => ({ memories: notGone(rows).map(toMemory) })),
        each(connectorsApi.list(), (rows) => ({ connectors: rows.map(toConnector) })),
        each(connectorsApi.store(), (rows) => ({ connectorStore: rows })),
        each(toolsApi.list(), (rows) => ({ availableTools: rows })),
      ])
      if (!fresh()) return
      set({
        workspaceLoading: false,
        workspaceFailed: results.some((r) => r.status === 'rejected'),
      })
    }
    loads.workspaceLoad = fetchWorkspace().finally(() => {
      loads.workspaceLoad = null
      loads.workspaceLoadedAt = Date.now()
    })
    return loads.workspaceLoad
  },
  ensureWorkspace: () =>
    loads.workspaceLoad ??
    (Date.now() - loads.workspaceLoadedAt < WORKSPACE_FRESH_MS ? Promise.resolve() : get().loadWorkspace()),
  ensureDesignTemplates: async () => {
    if (get().designTemplates.length > 0) return
    const rows = await designTemplatesApi.list().catch(() => null)
    if (rows) set({ designTemplates: rows })
  },
}) satisfies Partial<State>
