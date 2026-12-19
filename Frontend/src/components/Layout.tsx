import type { ReactNode } from 'react'
import { useState } from 'react'
import { formatLabel } from '../lib/format'
import { useLiveUpdates } from '../lib/live'
import { useQuery } from '../lib/query'
import { usePath } from '../lib/router'
import { useSession } from '../lib/session'
import type { Approval } from '../lib/types'
import { Button, Link } from './ui'

interface NavItem {
  to: string
  label: string
  managersOnly?: boolean
}

const NAVIGATION: { title: string; items: NavItem[] }[] = [
  {
    title: 'Sell',
    items: [
      { to: '/', label: 'Dashboard' },
      { to: '/approvals', label: 'Approvals' },
      { to: '/pipeline', label: 'Pipeline' },
      { to: '/deals', label: 'Deals' },
      { to: '/contacts', label: 'Contacts' },
      { to: '/accounts', label: 'Accounts' },
      { to: '/products', label: 'Products' },
    ],
  },
  {
    title: 'Work',
    items: [
      { to: '/tasks', label: 'Tasks' },
      { to: '/calendar', label: 'Calendar' },
      { to: '/messages', label: 'Messages' },
      { to: '/emails', label: 'Emails' },
    ],
  },
  {
    title: 'Automate',
    items: [
      { to: '/agents', label: 'Agents', managersOnly: true },
      { to: '/automations', label: 'Automations' },
    ],
  },
  {
    title: 'Manage',
    items: [
      { to: '/reports', label: 'Reports', managersOnly: true },
      { to: '/activity', label: 'Activity' },
      { to: '/import-export', label: 'Import and export' },
      { to: '/settings', label: 'Settings' },
    ],
  },
]

export function Layout({ children }: { children: ReactNode }) {
  const { me, canManage, signOut } = useSession()
  const path = usePath()
  const live = useLiveUpdates()
  const approvals = useQuery<Approval[]>('/approvals')
  const unread = useQuery<{ unread_count: number }>('/notifications/unread-count')
  // The menu belongs to the page it was opened on, so following a link closes it.
  const [menuPath, setMenuPath] = useState<string | null>(null)
  const menuOpen = menuPath === path
  const unreadCount = unread.data?.unread_count ?? 0
  const badges: Record<string, number | undefined> = { '/approvals': approvals.data?.length }

  return (
    <div className="shell">
      <a className="skip-link" href="#content">
        Skip to content
      </a>
      <aside className={menuOpen ? 'sidebar open' : 'sidebar'}>
        <div className="brand">
          <Link to="/">Acufy CRM</Link>
          <span className="menu-toggle">
            <Button label={menuOpen ? 'Close menu' : 'Open menu'} onClick={() => setMenuPath(menuOpen ? null : path)} small>
              Menu
            </Button>
          </span>
        </div>
        <nav aria-label="Main">
          {NAVIGATION.map((group) => (
            <div key={group.title}>
              <h2>{group.title}</h2>
              {group.items
                .filter((item) => canManage || !item.managersOnly)
                .map((item) => {
                  const active = item.to === '/' ? path === '/' : path === item.to || path.startsWith(`${item.to}/`)
                  return (
                    <Link className={active ? 'nav-item active' : 'nav-item'} key={item.to} to={item.to}>
                      {item.label}
                      {Boolean(badges[item.to]) && <span className="count">{badges[item.to]}</span>}
                    </Link>
                  )
                })}
            </div>
          ))}
        </nav>
        <div className="account">
          <strong>{me.full_name ?? me.email}</strong>
          <small>
            {formatLabel(me.role)} at {me.team_name}
          </small>
          <small>{live ? 'Live updates on' : 'Connecting to live updates…'}</small>
          {signOut && (
            <Button onClick={signOut} small>
              Sign out
            </Button>
          )}
        </div>
      </aside>
      <div className="main">
        <div className="topbar">
          {me.auth_disabled && <span className="demo-flag">Demo mode: sign-in is off</span>}
          <Link to="/notifications">
            Notifications {unreadCount > 0 && <span className="count">{unreadCount}</span>}
          </Link>
        </div>
        <main id="content">{children}</main>
      </div>
    </div>
  )
}
