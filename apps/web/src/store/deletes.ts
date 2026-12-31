/** Deletes held for their undo window. */
import type { HeldDelete, StoreGet, StoreSet } from '@/store/state'

/** Undo window for single deletes; leaving the page flushes pending ones. */
const UNDO_MS = 6_000

export function withoutKey<T>(record: Record<string, T>, key: string): Record<string, T> {
  if (!(key in record)) return record
  const { [key]: _gone, ...rest } = record
  return rest
}

/** Deletes whose requests have not been sent yet, so the page can flush them. */
const pendingDeletes = new Set<() => Promise<unknown>>()

/** Flushes held deletes as the page goes away (`pagehide` on phones), with `keepalive`. */
export function flushHeldDeletes(): Promise<unknown> {
  return Promise.allSettled([...pendingDeletes].map((flush) => flush()))
}

/** Whatever the row calls itself: artifacts have titles, the rest have names. */
export function nameOf(row: { title?: string; name?: string }): string {
  return row.title ?? row.name ?? ''
}

/** Removes the row from the screen now and sends the request after the undo window. */
export async function holdDelete(
  set: StoreSet,
  get: StoreGet,
  { label, restore, commit }: HeldDelete,
) {
  let cancelled = false
  // sent once, by the timer or by whatever flushes first
  const send = async () => {
    if (!pendingDeletes.delete(send) || cancelled) return
    window.clearTimeout(timer)
    if (get().pendingDelete === offer) set({ pendingDelete: null })
    await commit()
  }
  pendingDeletes.add(send)
  const timer = window.setTimeout(() => void send(), UNDO_MS)
  const offer = {
    label,
    undo: () => {
      cancelled = true
      window.clearTimeout(timer)
      pendingDeletes.delete(send)
      restore()
    },
  }
  set({ pendingDelete: offer })
}

if (typeof window !== 'undefined') {
  window.addEventListener('beforeunload', () => void flushHeldDeletes())
  window.addEventListener('pagehide', () => void flushHeldDeletes())
}
