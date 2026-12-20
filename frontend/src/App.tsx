import { useCallback, useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { User } from './api'
import './App.css'
import Tickets from './Tickets'
import Onboarding from './Onboarding'
import KnowledgeAdmin from './KnowledgeAdmin'
import JobAdmin from './JobAdmin'
import OperationsDashboard from './OperationsDashboard'
import AccountAdmin from './AccountAdmin'
import WebhookAdmin from './WebhookAdmin'

function errorMessage(error: unknown): string {
  return error instanceof Error
    ? error.message
    : 'Something went wrong. Please try again.'
}

export default function App() {
  const [user, setUser] = useState<User | null>(null)
  const [checkingSession, setCheckingSession] = useState(true)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [demoEnabled, setDemoEnabled] = useState(false)
  const handleSessionExpired = useCallback(() => {
    setUser(null)
    setError('Your session has expired. Please sign in again.')
  }, [])

  useEffect(() => {
    let active = true

    api.demoStatus()
      .then(({ enabled }) => {
        if (active) setDemoEnabled(enabled)
      })
      .catch(() => {
        // The regular sign-in form still works if demo status is unavailable.
      })

    api.me()
      .then((currentUser) => {
        if (active) setUser(currentUser)
      })
      .catch((requestError: unknown) => {
        if (!active) return

        if (
          requestError instanceof ApiError
          && requestError.status === 401
        ) {
          return
        }

        setError(errorMessage(requestError))
      })
      .finally(() => {
        if (active) setCheckingSession(false)
      })

    return () => {
      active = false
    }
  }, [])

  async function handleLogin() {
    setBusy(true)
    setError('')

    try {
      const currentUser = await api.login(email, password)
      setUser(currentUser)
      setPassword('')
    } catch (requestError) {
      setError(errorMessage(requestError))
    } finally {
      setBusy(false)
    }
  }

  async function handleStartDemo() {
    setBusy(true)
    setError('')

    try {
      const visitor = await api.startDemo()
      setUser(visitor)
      setPassword('')
    } catch (requestError) {
      setError(errorMessage(requestError))
    } finally {
      setBusy(false)
    }
  }

  async function handleSwitchDemoRole() {
    if (!user?.is_demo || busy) return

    const targetRole = user.role === 'agent' ? 'customer' : 'agent'
    setBusy(true)
    setError('')

    try {
      setUser(await api.switchDemoRole(targetRole))
    } catch (requestError) {
      if (requestError instanceof ApiError && requestError.status === 401) {
        handleSessionExpired()
      } else {
        setError(errorMessage(requestError))
      }
    } finally {
      setBusy(false)
    }
  }

  async function handleLogout() {
    setBusy(true)
    setError('')

    try {
      await api.logout()
      setUser(null)
      setPassword('')
    } catch (requestError) {
      setError(errorMessage(requestError))
    } finally {
      setBusy(false)
    }
  }

  if (checkingSession) {
    return <p role="status">Checking your session…</p>
  }

  return (
    <main className="container py-5">
      <h1 className="display-5 fw-bold mb-4">SupportDesk AI</h1>

      {error && <p className="alert alert-danger" role="alert">{error}</p>}

      {user ? (
        <section>
          <h2 className="h4 mb-4">Signed in</h2>
          <p>{user.email}</p>
          <p>Role: {user.role}</p>

          {user.is_demo && (
            <button
              type="button"
              onClick={handleSwitchDemoRole}
              disabled={busy}
              className="btn btn-outline-light me-2 mb-4"
            >
              {user.role === 'agent'
                ? 'Switch to customer view'
                : 'Switch to agent view'}
            </button>
          )}

          <button
            type="button"
            onClick={handleLogout}
            disabled={busy}
            className="btn btn-outline-light mb-4"
          >
            {busy ? 'Signing out…' : 'Sign out'}
          </button>
          {user.role === 'admin' && !user.is_demo && (
            <>
              <AccountAdmin key={`accounts-${user.id}`} onSessionExpired={handleSessionExpired} />
              <WebhookAdmin key={`webhook-${user.id}`} onSessionExpired={handleSessionExpired} />
              <KnowledgeAdmin key={user.id} onSessionExpired={handleSessionExpired} />
              <OperationsDashboard
                key={`operations-${user.id}`}
                onSessionExpired={handleSessionExpired}
              />
              <JobAdmin key={`jobs-${user.id}`} onSessionExpired={handleSessionExpired} />
            </>
          )}
          <Tickets
            key={user.id}
            role={user.role}
            onSessionExpired={handleSessionExpired}
            canUploadAttachments={!user.is_demo}
          />
        </section>
      ) : (
        <>
          <form
            className="app-panel login-panel"
            onSubmit={(event) => {
            event.preventDefault()
            void handleLogin()
          }}
        >
          <h2 className="h4 mb-4">Sign in</h2>

          <fieldset disabled={busy}>
              <legend className="visually-hidden">Account details</legend>

            <p>
              <label className="form-label d-block">
                Email
                <input
                  type="email"
                  autoComplete="username"
                  className="form-control"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  required
                />
              </label>
            </p>

            <p>
              <label className="form-label d-block">
                Password
                <input
                  type="password"
                  autoComplete="current-password"
                  className="form-control"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                />
              </label>
            </p>

            <button type="submit" className="btn btn-light w-100">
              {busy ? 'Signing in…' : 'Sign in'}
            </button>
          </fieldset>
          {demoEnabled && (
            <button
              type="button"
              className="btn btn-outline-light w-100 mt-3"
              onClick={handleStartDemo}
              disabled={busy}
            >
              Try live demo
            </button>
          )}
        </form>
          <Onboarding onAccountCreated={(accountEmail) => {
            setEmail(accountEmail)
            setPassword('')
            setError('')
          }} />
        </>
      )}
    </main>
  )
}