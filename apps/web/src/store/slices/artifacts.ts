import { agentsApi, artifactsApi, connectorsApi, projectsApi, skillsApi } from '@/lib/api'
import { leaveOffice, officeDirty } from '@/lib/officeGuard'
import { ARTIFACT_PAGE, loads, notGone, sameFilter, touchWorkspace } from '@/store/loads'
import { mergeArtifacts, toArtifact, withShown } from '@/store/rows'
import type { State, StoreGet, StoreSet } from '@/store/state'

export const artifactsSlice = (set: StoreSet, get: StoreGet) => ({
  artifactsLoading: true,
  artifactFilter: {},
  artifactCounts: null,
  artifactsFailed: false,
  artifacts: [],
  versionAsk: null,
  openArtifactAt: (id, version) => {
    set({ versionAsk: version === undefined ? null : { artifactId: id, version } })
    get().openArtifact(id)
  },
  clearVersionAsk: () => set({ versionAsk: null }),
  openArtifactId: null,
  /** Refetches on open, so the panel never edits a stale copy. */
  openArtifact: (id) => {
    const open = () => {
      set({ openArtifactId: id })
      if (id) void get().refreshArtifact(id)
    }
    // closing an office document, or opening another, asks first about its unsaved edits
    if (get().openArtifactId && get().openArtifactId !== id && officeDirty()) {
      void leaveOffice().then((go) => go && open())
      return
    }
    open()
  },
  artifactVersions: {},
  noteArtifactVersion: (id, version) =>
    set((s) => (s.artifactVersions[id] === version ? s : { artifactVersions: { ...s.artifactVersions, [id]: version } })),
  refreshArtifact: async (id) => {
    const row = await artifactsApi.get(id).catch(() => null)
    if (!row) return null
    const fresh = toArtifact(row)
    set((s) => ({
      artifacts: s.artifacts.some((a) => a.id === id)
        ? s.artifacts.map((a) => (a.id === id ? fresh : a))
        : [fresh, ...s.artifacts],
    }))
    return fresh
  },
  openWebDocumentAsFile: async (id) => {
    const file = toArtifact(await artifactsApi.asFile(id))
    set((s) => ({
      artifacts: [file, ...s.artifacts.filter((a) => a.id !== file.id)],
      openArtifactId: s.openArtifactId === id ? file.id : s.openArtifactId,
      sessions: s.sessions.map((c) => (c.artifactId === id ? { ...c, artifactId: file.id } : c)),
    }))
    return file
  },
  deleteMany: async (kind, ids) => {
    if (ids.length === 0) return 0
    touchWorkspace()
    const api = {
      projects: projectsApi,
      artifacts: artifactsApi,
      skills: skillsApi,
      agents: agentsApi,
      connectors: connectorsApi,
    }[kind]
    const { deleted } = await api.removeMany(ids)
    const gone = new Set(ids)
    set((s) => ({
      projects: kind === 'projects' ? s.projects.filter((r) => !gone.has(r.id)) : s.projects,
      artifacts: kind === 'artifacts' ? s.artifacts.filter((r) => !gone.has(r.id)) : s.artifacts,
      skills: kind === 'skills' ? s.skills.filter((r) => !gone.has(r.id)) : s.skills,
      agents: kind === 'agents' ? s.agents.filter((r) => !gone.has(r.id)) : s.agents,
      connectors:
        kind === 'connectors' ? s.connectors.filter((r) => !gone.has(r.id)) : s.connectors,
      // The server detaches sessions rather than deleting them.
      sessions:
        kind === 'projects'
          ? s.sessions.map((c) => (c.projectId && gone.has(c.projectId) ? { ...c, projectId: null } : c))
          : s.sessions,
    }))
    if (kind === 'projects') await get().loadWorkspace()
    // Gallery counts come from a separate query.
    if (kind === 'artifacts') await get().loadArtifacts()
    return deleted
  },
  loadArtifacts: async (filter) => {
    const next = sameFilter(filter ?? get().artifactFilter)
    const key = JSON.stringify(next)
    if (loads.artifactsInFlight === key) return
    loads.artifactsInFlight = key
    const epoch = ++loads.artifactsEpoch
    // A new filter clears the grid at once rather than showing the old kind's cards.
    if (JSON.stringify(get().artifactFilter) !== key) {
      set((s) => ({ artifacts: withShown([], s), artifactsLoading: true, artifactFilter: next }))
    }
    const [rows, counts] = await Promise.all([
      artifactsApi.list({ ...next, limit: ARTIFACT_PAGE }).catch(() => null),
      artifactsApi.counts(next.q).catch(() => null),
    ])
    if (loads.artifactsInFlight === key) loads.artifactsInFlight = null
    if (epoch !== loads.artifactsEpoch) return
    set((s) => ({
      artifacts: rows ? withShown(mergeArtifacts(notGone(rows).map(toArtifact), s.artifacts), s) : s.artifacts,
      artifactFilter: next,
      artifactCounts: counts ? counts.counts : s.artifactCounts,
      artifactsLoading: false,
      artifactsFailed: rows === null,
      artifactsMoreFailed: false,
    }))
  },
}) satisfies Partial<State>
