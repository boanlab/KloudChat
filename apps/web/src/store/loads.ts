/** Loads in flight, and what a late answer may not bring back. */
import type { ArtifactFilter } from '@/store/state'

/** Shared by the modules that start, finish and drop loads. */
export const loads = {
  /** Rows fetched so far: the clock of `rowFetchedAt`. */
  rowsFetched: 0,
  /** Bumped on every workspace write, so a stale fetch cannot overwrite newer state. */
  workspaceEpoch: 0,
  /** The workspace load running now, and the one queued behind it (`loadWorkspace`). */
  workspaceLoad: null as Promise<void> | null,
  workspaceAgain: null as Promise<void> | null,
  /** When the last workspace load finished (`ensureWorkspace` reuses it this long). */
  workspaceLoadedAt: 0,
  /** The usage report asked for last (`loadUsage`). */
  usageAsked: 0,
  /** Which artifact fetch is current; a stale reply must not overwrite a newer one. */
  artifactsEpoch: 0,
  /** Serialised filter currently being fetched; dedupes same-tick requests. */
  artifactsInFlight: null as string | null,
}

/** When each conversation's own row last arrived, against `loadSessions` started before it. */
export const rowFetchedAt = new Map<string, number>()

/** A change here (or a sign-out): a load in flight is stale, and so is the last one. */
export const touchWorkspace = () => {
  loads.workspaceLoadedAt = 0
  return ++loads.workspaceEpoch
}

export const WORKSPACE_FRESH_MS = 5_000

/** Rows deleted here whose requests are still held or on their way: no list brings them back. */
export const goneRows = new Set<string>()

export const notGone = <T extends { id: string }>(rows: T[]): T[] => rows.filter((row) => !goneRows.has(row.id))

/** Matches the server's page size. */
export const ARTIFACT_PAGE = 60

/** Unpinned conversations the sidebar asks for; 모든 대화 보기 pages through the rest. */
export const SIDEBAR_SESSIONS = 100

/** Canonical filter shape, so equal filters serialise identically. */
export function sameFilter(filter: ArtifactFilter): ArtifactFilter {
  const kind = filter.kind || undefined
  const q = filter.q?.trim() || undefined
  return { ...(kind ? { kind } : {}), ...(q ? { q } : {}) }
}
