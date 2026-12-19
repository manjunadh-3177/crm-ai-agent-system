import { Auth0Provider } from '@auth0/auth0-react'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { SignedInApp, Workspace } from './App'
import { navigate } from './lib/router'
import './styles.css'

const domain = import.meta.env.VITE_AUTH0_DOMAIN
const clientId = import.meta.env.VITE_AUTH0_CLIENT_ID

const app =
  domain && clientId ? (
    <Auth0Provider
      authorizationParams={{
        redirect_uri: window.location.origin,
        audience: import.meta.env.VITE_AUTH0_AUDIENCE || undefined,
      }}
      cacheLocation="localstorage"
      clientId={clientId}
      domain={domain}
      onRedirectCallback={(appState) => navigate(appState?.returnTo ?? '/', { replace: true })}
      useRefreshTokens
      useRefreshTokensFallback
    >
      <SignedInApp />
    </Auth0Provider>
  ) : (
    // Without Auth0 settings this is the demo, which needs a backend with AUTH_DISABLED=true.
    <Workspace />
  )

createRoot(document.getElementById('root')!).render(<StrictMode>{app}</StrictMode>)
