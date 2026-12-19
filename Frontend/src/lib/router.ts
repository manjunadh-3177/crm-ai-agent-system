/** URL routing on the browser history, so links, reloads and the back button work. */

import { useSyncExternalStore } from 'react'

const CHANGE = 'acufy:navigate'

export function navigate(to: string, { replace = false } = {}): void {
  if (replace) window.history.replaceState(null, '', to)
  else window.history.pushState(null, '', to)
  window.dispatchEvent(new Event(CHANGE))
  window.scrollTo(0, 0)
}

function subscribe(listener: () => void): () => void {
  window.addEventListener('popstate', listener)
  window.addEventListener(CHANGE, listener)
  return () => {
    window.removeEventListener('popstate', listener)
    window.removeEventListener(CHANGE, listener)
  }
}

export function usePath(): string {
  return useSyncExternalStore(subscribe, () => window.location.pathname)
}

/** Address of the page that shows a record, if there is one. */
export function recordPath(type: string | null, id: string | null): string | null {
  switch (type) {
    case 'contact':
    case 'lead':
      return id && `/contacts/${id}`
    case 'deal':
      return id && `/deals/${id}`
    case 'account':
      return id && `/accounts/${id}`
    case 'product':
      return '/products'
    case 'task':
      return '/tasks'
    case 'meeting':
      return '/calendar'
    case 'sms_message':
      return '/messages'
    case 'agent_approval':
    case 'approval':
      return '/approvals'
    case 'agent_run':
      return '/agents'
    case 'automation_rule':
      return '/automations'
    default:
      return null
  }
}
