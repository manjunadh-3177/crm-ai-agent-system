import { useAuth0 } from '@auth0/auth0-react'
import { lazy, Suspense, useLayoutEffect, type ComponentType } from 'react'
import { Layout } from './components/Layout'
import { SignInPage } from './components/SignInPage'
import { Button, Card, ErrorNotice, Link, Loading, Page, Toaster } from './components/ui'
import { setTokenSource } from './lib/api'
import { useQuery } from './lib/query'
import { usePath } from './lib/router'
import { SessionContext, type Session } from './lib/session'
import type { Me } from './lib/types'

interface Route {
  page: ComponentType
  /** Page for one record, at /section/:id. */
  detail?: ComponentType<{ id: string }>
  managersOnly?: boolean
}

const ROUTES: Record<string, Route> = {
  '': { page: lazy(() => import('./pages/DashboardPage')) },
  approvals: { page: lazy(() => import('./pages/ApprovalsPage')) },
  pipeline: { page: lazy(() => import('./pages/PipelinePage')) },
  deals: { page: lazy(() => import('./pages/DealsPage')), detail: lazy(() => import('./pages/DealPage')) },
  contacts: { page: lazy(() => import('./pages/ContactsPage')), detail: lazy(() => import('./pages/ContactPage')) },
  accounts: { page: lazy(() => import('./pages/AccountsPage')), detail: lazy(() => import('./pages/AccountPage')) },
  products: { page: lazy(() => import('./pages/ProductsPage')) },
  tasks: { page: lazy(() => import('./pages/TasksPage')) },
  calendar: { page: lazy(() => import('./pages/CalendarPage')) },
  messages: { page: lazy(() => import('./pages/MessagesPage')) },
  emails: { page: lazy(() => import('./pages/EmailsPage')) },
  agents: { page: lazy(() => import('./pages/AgentsPage')), managersOnly: true },
  automations: { page: lazy(() => import('./pages/AutomationsPage')) },
  reports: { page: lazy(() => import('./pages/ReportsPage')), managersOnly: true },
  activity: { page: lazy(() => import('./pages/ActivityPage')) },
  'import-export': { page: lazy(() => import('./pages/ImportExportPage')) },
  settings: { page: lazy(() => import('./pages/SettingsPage')) },
  notifications: { page: lazy(() => import('./pages/NotificationsPage')) },
}

/** Sign in with Auth0, then show the workspace. */
export function SignedInApp() {
  const { isLoading, isAuthenticated, error, loginWithRedirect, logout, getAccessTokenSilently } = useAuth0()

  // A layout effect runs before the effects that load data, so the first request already has a token.
  useLayoutEffect(() => setTokenSource(getAccessTokenSilently), [getAccessTokenSilently])

  if (isLoading) return <Loading />
  if (!isAuthenticated) {
    const appState = { returnTo: window.location.pathname + window.location.search }
    return (
      <SignInPage
        error={error?.message}
        onSignIn={() => void loginWithRedirect({ appState })}
        onSignUp={() => void loginWithRedirect({ appState, authorizationParams: { screen_hint: 'signup' } })}
      />
    )
  }
  return <Workspace signOut={() => void logout({ logoutParams: { returnTo: window.location.origin } })} />
}

/** The CRM itself. Without `signOut` it runs in demo mode. */
export function Workspace({ signOut }: { signOut?: () => void }) {
  const me = useQuery<Me>('/me')
  if (!me.data) {
    return (
      <main className="sign-in">
        {me.error ? (
          <Card title="The workspace could not be opened">
            <ErrorNotice message={me.error} onRetry={me.reload} />
            {signOut && <Button onClick={signOut}>Sign out</Button>}
          </Card>
        ) : (
          <Loading />
        )}
      </main>
    )
  }
  const session: Session = {
    me: me.data,
    canManage: me.data.role !== 'rep',
    isAdmin: me.data.role === 'admin',
    signOut,
  }
  return (
    <SessionContext value={session}>
      <Layout>
        <CurrentPage canManage={session.canManage} />
      </Layout>
      <Toaster />
    </SessionContext>
  )
}

function CurrentPage({ canManage }: { canManage: boolean }) {
  const [section = '', id, ...rest] = usePath().split('/').filter(Boolean)
  const route = Object.hasOwn(ROUTES, section) && rest.length === 0 ? ROUTES[section] : undefined
  const { page: ListPage, detail: DetailPage, managersOnly } = route ?? {}

  if (managersOnly && !canManage) {
    return (
      <Page title="Managers only">
        <Card>Ask an admin for a manager role to open this page.</Card>
      </Page>
    )
  }
  if (id && DetailPage) {
    return (
      <Suspense fallback={<Loading />}>
        <DetailPage id={id} key={id} />
      </Suspense>
    )
  }
  if (!id && ListPage) {
    return (
      <Suspense fallback={<Loading />}>
        <ListPage />
      </Suspense>
    )
  }
  return (
    <Page title="Page not found">
      <Card>
        <Link to="/">Go to the dashboard</Link>
      </Card>
    </Page>
  )
}
