/** The signed-in user. */

import { createContext, useContext } from 'react'
import type { Me } from './types'

export interface Session {
  me: Me
  /** Admins and managers see reports and agents, and change automations. */
  canManage: boolean
  isAdmin: boolean
  /** Missing in demo mode, where there is nothing to sign out of. */
  signOut?: () => void
}

export const SessionContext = createContext<Session | null>(null)

export function useSession(): Session {
  const session = useContext(SessionContext)
  if (!session) throw new Error('useSession needs a SessionContext above it.')
  return session
}
