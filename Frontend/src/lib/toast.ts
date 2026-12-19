/** Short messages in the corner of the screen. */

import { useSyncExternalStore } from 'react'

export interface Toast {
  id: number
  text: string
  tone: 'success' | 'error'
}

let toasts: readonly Toast[] = []
let nextId = 1
const listeners = new Set<() => void>()

function update(next: readonly Toast[]): void {
  toasts = next
  for (const listener of listeners) listener()
}

export function dismissToast(id: number): void {
  update(toasts.filter((toast) => toast.id !== id))
}

export function showToast(text: string, tone: Toast['tone'] = 'success'): void {
  const id = nextId++
  update([...toasts.slice(-3), { id, text, tone }])
  setTimeout(() => dismissToast(id), tone === 'error' ? 9000 : 5000)
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useToasts(): readonly Toast[] {
  return useSyncExternalStore(subscribe, () => toasts)
}
