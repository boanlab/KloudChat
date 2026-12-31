import { adminApi, errorMessage, usageApi } from '@/lib/api'
import { tr } from '@/store/state'
import type { State, StoreGet, StoreSet } from '@/store/state'
import { applyUserChange } from '@/store/users'

export const adminSlice = (set: StoreSet, get: StoreGet) => ({
  users: [],
  usersLoading: false,
  usersPage: null,
  usersQuery: null,
  governance: null,
  loadGovernance: async () => {
    const policy = await usageApi.governance().catch(() => null)
    if (policy) set({ governance: policy })
  },
  setGovernance: async (patch) => {
    // Optimistic; the reload below is what the screen trusts.
    set((s) => (s.governance ? { governance: { ...s.governance, ...patch } } : s))
    const result = await usageApi.setGovernance(patch).catch((err) => {
      // The reload puts the saved policy back on screen; say the change did not hold.
      get().setToast({ text: errorMessage(err, tr('정책을 저장하지 못했습니다. 이전에 저장된 값을 다시 표시합니다.')) })
      return null
    })
    await get().loadGovernance()
    return result?.clearedMessages ?? 0
  },
  loadUsers: async (query) => {
    const asked = query ?? get().usersQuery
    if (!asked) return
    set({ usersLoading: true, usersQuery: asked })
    try {
      const { items, ...page } = await adminApi.usersPage(asked)
      // A later query has been asked meanwhile: its answer is the one to show.
      if (get().usersQuery !== asked) return
      set({ users: items ?? [], usersPage: page.counts ? page : null, usersLoading: false })
    } catch {
      if (get().usersQuery === asked) set({ usersLoading: false })
    }
  },
  approveUser: (id, monthlyCredits) =>
    applyUserChange(set, get, adminApi.approve(id, monthlyCredits), true),
  rejectUser: (id) => applyUserChange(set, get, adminApi.reject(id), true),
  suspendUser: (id) => applyUserChange(set, get, adminApi.suspend(id), true),
  reinstateUser: (id) => applyUserChange(set, get, adminApi.reinstate(id), true),
  rotateLitellmKey: (id) => applyUserChange(set, get, adminApi.rotateLitellmKey(id)),
  setUserModels: (id, models) => applyUserChange(set, get, adminApi.setUserModels(id, models)),
  removeUser: async (id, purgeFiles = true) => {
    await adminApi.removeUser(id, purgeFiles)
    set((s) => ({ users: s.users.filter((u) => u.id !== id) }))
    void get().loadUsers()
  },
  setUserCredits: (id, monthlyCredits) =>
    applyUserChange(set, get, adminApi.setCredits(id, monthlyCredits), true),
  setUserRole: (id, role) => applyUserChange(set, get, adminApi.setRole(id, role)),
  updateUser: (id, patch) => applyUserChange(set, get, adminApi.updateUser(id, patch), true),
  resetUserPassword: (id, password) =>
    applyUserChange(set, get, adminApi.resetPassword(id, password)),
  replaceLitellmKey: (id, key) => applyUserChange(set, get, adminApi.replaceLitellmKey(id, key)),
}) satisfies Partial<State>
