import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from './api'

type Mode = 'register' | 'join' | 'activate'

export default function Onboarding({ onAccountCreated }: {
    onAccountCreated: (email: string) => void
}) {
    const [activationToken, setActivationToken] = useState(
        () => new URLSearchParams(window.location.hash.slice(1)).get('activate') ?? '',
    )
    const [mode, setMode] = useState<Mode | null>(activationToken ? 'activate' : null)

    const [registrationEnabled, setRegistrationEnabled] = useState(false)
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState('')
    const [message, setMessage] = useState('')

    useEffect(() => {
        let active = true
        api.registrationStatus()
            .then(({ enabled }) => { if (active) setRegistrationEnabled(enabled) })
            .catch(() => { /* Sign-in and invitation joining still work. */ })
        return () => { active = false }
    }, [])

    useEffect(() => {
        function clearFragment() {
            window.history.replaceState(null, '', window.location.pathname + window.location.search)
        }

        function openActivationLink() {
            const token = new URLSearchParams(window.location.hash.slice(1)).get('activate')
            if (!token) return
            setActivationToken(token)
            setMode('activate')
            setError('')
            setMessage('')
            clearFragment()
        }

        if (new URLSearchParams(window.location.hash.slice(1)).has('activate')) clearFragment()
        window.addEventListener('hashchange', openActivationLink)
        return () => window.removeEventListener('hashchange', openActivationLink)
    }, [])

    function selectMode(next: Mode | null) {
        setMode(next)
        setError('')
        setMessage('')
    }

    async function submit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        if (!mode || busy) return
        const form = new FormData(event.currentTarget)
        const value = (name: string) => String(form.get(name) ?? '')
        setBusy(true)
        setError('')

        try {
            if (mode === 'register') {
                await api.requestRegistration(value('organisation'), value('email'))
                setMode(null)
                setMessage('Check your email for an activation link.')
                return
            }

            const account = mode === 'activate'
                ? await api.activateRegistration(activationToken, value('password'))
                : await api.acceptInvitation(value('token').trim(), value('password'))
            onAccountCreated(account.email)
            setActivationToken('')
            setMode(null)
            setMessage('Account created. Sign in with your new password.')
        } catch (failure) {
            setError(failure instanceof Error ? failure.message : 'Could not create the account.')
        } finally {
            setBusy(false)
        }
    }

    return (
        <section className="login-panel mt-3" aria-label="Account setup">
            {message && <p role="status">{message}</p>}
            {mode === null ? (
                <div className="d-flex flex-wrap gap-2">
                    {registrationEnabled && (
                        <button type="button" className="btn btn-outline-light"
                            onClick={() => selectMode('register')}>Create an organisation</button>
                    )}
                    <button type="button" className="btn btn-outline-light"
                        onClick={() => selectMode('join')}>Join with an invitation</button>
                </div>
            ) : (
                <form key={mode} className="app-panel" onSubmit={submit}>
                        <h2 className="h5">{mode === 'activate' ? 'Choose a password' : mode === 'register' ? 'Create an organisation' : 'Join with an invitation'}</h2>
                    {error && <p className="alert alert-danger" role="alert">{error}</p>}
                    <fieldset disabled={busy}>
                        {mode === 'register' ? (
                            <>
                                <label className="form-label d-block">
                                    Organisation name
                                    <input name="organisation" className="form-control" maxLength={200} required />
                                </label>
                                <label className="form-label d-block">
                                    New account email
                                    <input name="email" type="email" className="form-control" autoComplete="username" required />
                                </label>
                            </>
                            ) : mode === 'join' ? (
                            <label className="form-label d-block">
                                Invitation token
                                <input name="token" type="password" className="form-control" autoComplete="off" required />
                            </label>
                                ) : null}
                            {mode !== 'register' && (
                        <label className="form-label d-block">
                            New password
                            <input name="password" type="password" className="form-control"
                                autoComplete="new-password" minLength={12} maxLength={1024} required />
                        </label>
                            )}
                        <button type="submit" className="btn btn-light me-2">
                            {busy ? 'Working…' : mode === 'register' ? 'Send activation link' : 'Create account'}
                        </button>
                        <button type="button" className="btn btn-outline-light"
                            onClick={() => selectMode(null)}>Cancel</button>
                    </fieldset>
                </form>
            )}
        </section>
    )
}