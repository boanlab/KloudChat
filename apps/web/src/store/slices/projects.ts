import { errorMessage, filesApi, projectsApi } from '@/lib/api'
import type { Project } from '@/types'
import { holdDelete } from '@/store/deletes'
import { goneRows, touchWorkspace } from '@/store/loads'
import { shownProject, toProject, toProjectFile } from '@/store/rows'
import { tr } from '@/store/state'
import type { State, StoreGet, StoreSet } from '@/store/state'

export const projectsSlice = (set: StoreSet, get: StoreGet) => ({
  projects: [],
  createProject: async (p) => {
    touchWorkspace()
    const row = await projectsApi.create(p)
    set((s) => ({ projects: [toProject(row), ...s.projects] }))
    return row.id
  },
  updateProject: async (id, patch) => {
    touchWorkspace()
    const before = get().projects.find((p) => p.id === id)
    set((s) => ({ projects: s.projects.map((p) => (p.id === id ? { ...p, ...patch } : p)) }))
    try {
      const row = await projectsApi.update(id, patch as never)
      set((s) => ({ projects: s.projects.map((p) => (p.id === id ? shownProject(row) : p)) }))
      return true
    } catch (err) {
      // The fields this change touched go back to what the server still has.
      if (before) {
        const back = Object.fromEntries(
          Object.keys(patch).map((key) => [key, before[key as keyof Project]]),
        )
        set((s) => ({ projects: s.projects.map((p) => (p.id === id ? { ...p, ...back } : p)) }))
      }
      set({ notice: errorMessage(err, tr('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
      return false
    }
  },
  deleteProject: async (id) => {
    touchWorkspace()
    set((s) => ({
      projects: s.projects.filter((p) => p.id !== id),
      // The server detaches sessions rather than deleting them.
      sessions: s.sessions.map((c) => (c.projectId === id ? { ...c, projectId: null } : c)),
    }))
    await projectsApi.remove(id).catch(async (err) => {
      // The project comes back from the server; say why instead of letting it reappear silently.
      await get().loadWorkspace()
      get().setToast({
        text: errorMessage(err, tr('프로젝트를 삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.')),
        action: { label: tr('다시 시도'), run: () => void get().deleteProject(id) },
      })
    })
  },
  uploadFile: async (file, opts) => {
    touchWorkspace()
    // A file for an unsent conversation creates it: the file belongs to that conversation.
    if (opts?.sessionId) opts = { ...opts, sessionId: await get().ensureSession(opts.sessionId) }
    const row = await filesApi.upload(file, opts)
    if (opts?.projectId) {
      set((s) => ({
        projects: s.projects.map((p) =>
          p.id === opts.projectId ? { ...p, files: [toProjectFile(row), ...p.files] } : p,
        ),
      }))
    }
    return row
  },
  refreshProjectFile: (row) =>
    set((s) => ({
      projects: s.projects.map((p) =>
        p.files.some((f) => f.id === row.id)
          ? { ...p, files: p.files.map((f) => (f.id === row.id ? toProjectFile(row) : f)) }
          : p,
      ),
    })),
  addProjectFile: (projectId, row) =>
    set((s) => ({
      projects: s.projects.map((p) =>
        p.id === projectId
          ? { ...p, files: [toProjectFile(row), ...p.files.filter((f) => f.id !== row.id)] }
          : p,
      ),
    })),
  reindexProject: async (projectId) => {
    const counts = await projectsApi.reindex(projectId)
    const row = await projectsApi.get(projectId)
    set((s) => ({ projects: s.projects.map((p) => (p.id === projectId ? shownProject(row) : p)) }))
    return counts
  },
  addProjectUrl: async (projectId, url) => {
    touchWorkspace()
    const row = await filesApi.addProjectUrl(projectId, url)
    set((s) => ({
      projects: s.projects.map((p) =>
        p.id === projectId ? { ...p, files: [toProjectFile(row), ...p.files] } : p,
      ),
    }))
    return row
  },
  deleteFile: async (id) => {
    touchWorkspace()
    const project = get().projects.find((p) => p.files.some((f) => f.id === id))
    const removed = project?.files.find((f) => f.id === id)
    set((s) => ({
      projects: s.projects.map((p) => ({ ...p, files: p.files.filter((f) => f.id !== id) })),
    }))
    if (!project || !removed) return
    goneRows.add(id)
    const at = project.files.indexOf(removed)
    const putBack = () => {
      goneRows.delete(id)
      set((s) => ({
        projects: s.projects.map((p) =>
          p.id !== project.id || p.files.some((f) => f.id === id)
            ? p
            : { ...p, files: [...p.files.slice(0, at), removed, ...p.files.slice(at)] },
        ),
      }))
    }
    await holdDelete(set, get, {
      label: removed.name,
      restore: () => {
        putBack()
        set({ pendingDelete: null })
      },
      commit: () =>
        filesApi.remove(id).catch((err: unknown) => {
          putBack()
          const failed = tr('삭제하지 못했습니다: {name}').replace('{name}', removed.name)
          set({ notice: errorMessage(err, failed) })
        }),
    })
  },
}) satisfies Partial<State>
