/** Accounts changed by an administrator. */
import type { User } from '@/types'
import type { StoreGet, StoreSet } from '@/store/state'

/** Applies an admin mutation's returned row (a self-edit also updates `user`); `reorders` reloads the page for tab counts and order. */
export async function applyUserChange(set: StoreSet, get: StoreGet, pending: Promise<User>, reorders = false) {
  const updated = await pending
  set((s) => ({
    users: s.users.map((u) => (u.id === updated.id ? updated : u)),
    user: s.user?.id === updated.id ? updated : s.user,
  }))
  if (reorders) void get().loadUsers()
}
