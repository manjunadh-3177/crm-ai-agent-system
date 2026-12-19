/**
 * A small cache for GET requests.
 *
 * Components that use the same path share one request. Cached data shows at once and is
 * refreshed in the background, so pages never flash back to a loading state.
 */

import { useCallback, useState, useSyncExternalStore } from 'react'
import { api, errorMessage } from './api'
import { showToast } from './toast'

interface Snapshot {
  data?: unknown
  error?: string
}

interface Entry {
  snapshot: Snapshot
  listeners: Set<() => void>
  /** Number of the latest request. Older responses are ignored. */
  request: number
}

export interface Query<T> {
  data: T | undefined
  error: string | undefined
  loading: boolean
  reload: () => void
}

const EMPTY: Snapshot = {}
const entries = new Map<string, Entry>()

function publish(entry: Entry, snapshot: Snapshot): void {
  entry.snapshot = snapshot
  for (const listener of entry.listeners) listener()
}

async function load(path: string, entry: Entry): Promise<void> {
  const request = ++entry.request
  try {
    const data = await api.get(path)
    if (entry.request === request) publish(entry, { data })
  } catch (error) {
    if (entry.request === request) publish(entry, { data: entry.snapshot.data, error: errorMessage(error) })
  }
}

/** Refresh everything on screen and forget the rest. Call this after any change. */
export function invalidate(): void {
  for (const [path, entry] of entries) {
    if (entry.listeners.size > 0) void load(path, entry)
    else entries.delete(path)
  }
}

/** Load `path` and keep it up to date. Pass null to load nothing yet. */
export function useQuery<T>(path: string | null): Query<T> {
  const subscribe = useCallback(
    (listener: () => void) => {
      if (path === null) return () => undefined
      let entry = entries.get(path)
      if (!entry) {
        entry = { snapshot: EMPTY, listeners: new Set(), request: 0 }
        entries.set(path, entry)
      }
      const current = entry
      current.listeners.add(listener)
      if (current.listeners.size === 1) void load(path, current)
      return () => {
        current.listeners.delete(listener)
      }
    },
    [path],
  )
  const getSnapshot = () => (path === null ? EMPTY : (entries.get(path)?.snapshot ?? EMPTY))
  const snapshot = useSyncExternalStore(subscribe, getSnapshot)
  const reload = useCallback(() => {
    const entry = path === null ? undefined : entries.get(path)
    if (path !== null && entry) void load(path, entry)
  }, [path])

  return {
    data: snapshot.data as T | undefined,
    error: snapshot.error,
    loading: path !== null && snapshot.data === undefined && snapshot.error === undefined,
    reload,
  }
}

/**
 * Run a change: block double clicks, refresh the screen, and report the outcome.
 * Resolves to undefined when the change failed; the user has then seen the reason.
 */
export function useAction() {
  const [busy, setBusy] = useState(false)

  async function run<T>(action: () => Promise<T>, message?: string | ((result: T) => string)): Promise<T | undefined> {
    setBusy(true)
    try {
      const result = await action()
      if (message) showToast(typeof message === 'string' ? message : message(result))
      return result
    } catch (error) {
      showToast(errorMessage(error), 'error')
      return undefined
    } finally {
      setBusy(false)
      // Also after a failure: it often means that the screen was out of date.
      invalidate()
    }
  }

  return { busy, run }
}
