import { useCallback, useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { User } from './api'
import './App.css'
import Tickets from './Tickets'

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
  const handleSessionExpired = useCallback(() => {
    setUser(null)
    setError('Your session has expired. Please sign in again.')
  }, [])

  useEffect(() => {
    let active = true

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
    <main>
      <h1>SupportDesk AI</h1>

      {error && <p role="alert">{error}</p>}

      {user ? (
        <section>
          <h2>Signed in</h2>
          <p>{user.email}</p>
          <p>Role: {user.role}</p>

          <button
            type="button"
            onClick={handleLogout}
            disabled={busy}
          >
            {busy ? 'Signing out…' : 'Sign out'}
          </button>
          <Tickets
            key={user.id}
            onSessionExpired={handleSessionExpired}
          />
        </section>
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault()
            void handleLogin()
          }}
        >
          <h2>Sign in</h2>

          <fieldset disabled={busy}>
            <legend>Account details</legend>

            <p>
              <label>
                Email
                <input
                  type="email"
                  autoComplete="username"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  required
                />
              </label>
            </p>

            <p>
              <label>
                Password
                <input
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                />
              </label>
            </p>

            <button type="submit">
              {busy ? 'Signing in…' : 'Sign in'}
            </button>
          </fieldset>
        </form>
      )}
    </main>
  )
}