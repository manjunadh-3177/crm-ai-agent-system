import { Button } from './ui'

interface SignInPageProps {
  error?: string
  onSignIn: () => void
  onSignUp: () => void
}

export function SignInPage({ error, onSignIn, onSignUp }: SignInPageProps) {
  return (
    <main className="sign-in">
      <section className="card">
        <p className="brand-mark">Acufy CRM</p>
        <h1>Sales follow-up by AI agents, approved by you.</h1>
        <p>
          Agents score leads, watch deals and write drafts. Every message passes a compliance check and waits for your
          approval.
        </p>
        {error && (
          <p className="notice bad" role="alert">
            {error}
          </p>
        )}
        <div className="actions">
          <Button onClick={onSignIn} variant="primary">
            Sign in
          </Button>
          <Button onClick={onSignUp}>Create an account</Button>
        </div>
      </section>
    </main>
  )
}
