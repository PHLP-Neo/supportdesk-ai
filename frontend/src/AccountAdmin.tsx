import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api'
import type { CreatedInvitation, OrganisationAccount } from './api'

const PAGE_SIZE = 20

export default function AccountAdmin({ onSessionExpired }: {
    onSessionExpired: () => void
}) {
    const [page, setPage] = useState({ offset: 0 })
    const [accounts, setAccounts] = useState<OrganisationAccount[]>([])
    const [loading, setLoading] = useState(true)
    const [listError, setListError] = useState('')
    const [inviting, setInviting] = useState(false)
    const [inviteError, setInviteError] = useState('')
    const [invitation, setInvitation] = useState<CreatedInvitation | null>(null)
    const inviteRequest = useRef<AbortController | null>(null)
    const [changingRoleId, setChangingRoleId] = useState<number | null>(null)
    const [roleError, setRoleError] = useState('')
    const [roleMessage, setRoleMessage] = useState('')
    const roleRequest = useRef<AbortController | null>(null)

    useEffect(() => {
        const controller = new AbortController()
        api.listAccounts(PAGE_SIZE + 1, page.offset, controller.signal)
            .then((rows) => {
                if (!controller.signal.aborted) setAccounts(rows)
            })
            .catch((failure: unknown) => {
                if (controller.signal.aborted) return
                if (failure instanceof ApiError && failure.status === 401) {
                    onSessionExpired()
                    return
                }
                setListError('Unable to load organisation accounts.')
            })
            .finally(() => {
                if (!controller.signal.aborted) setLoading(false)
            })
        return () => controller.abort()
    }, [page, onSessionExpired])

    useEffect(() => () => {
        inviteRequest.current?.abort()
        roleRequest.current?.abort()
    }, [])

    function loadPage(offset: number) {
        setListError('')
        setLoading(true)
        setPage({ offset })
    }

    async function invite(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        if (inviteRequest.current) return

        const form = event.currentTarget
        const fields = new FormData(form)
        const email = String(fields.get('email') ?? '').trim()
        const role = fields.get('role') === 'agent' ? 'agent' : 'customer'
        const controller = new AbortController()
        inviteRequest.current = controller

        setInvitation(null)
        setInviteError('')
        setInviting(true)

        try {
            const created = await api.createInvitation(email, role, controller.signal)
            if (!controller.signal.aborted) {
                setInvitation(created)
                form.reset()
            }
        } catch (failure: unknown) {
            if (controller.signal.aborted) return
            if (failure instanceof ApiError && failure.status === 401) {
                onSessionExpired()
                return
            }
            setInviteError(failure instanceof Error ? failure.message : 'Unable to create invitation.')
        } finally {
            inviteRequest.current = null
            if (!controller.signal.aborted) setInviting(false)
        }
    }

    async function changeRole(account: OrganisationAccount) {
        if (account.role === 'admin' || roleRequest.current) return

        const role = account.role === 'agent' ? 'customer' : 'agent'
        const controller = new AbortController()
        roleRequest.current = controller
        setChangingRoleId(account.id)
        setRoleError('')
        setRoleMessage('')

        try {
            const updated = await api.changeAccountRole(account.id, role, controller.signal)
            if (controller.signal.aborted) return

            setAccounts((rows) => rows.map((row) => row.id === updated.id ? updated : row))
            setRoleMessage(`${updated.email} is now ${updated.role}. They need to sign in again.`)
        } catch (failure: unknown) {
            if (controller.signal.aborted) return
            if (failure instanceof ApiError && failure.status === 401) {
                onSessionExpired()
                return
            }
            setRoleError(failure instanceof Error ? failure.message : 'Unable to change role.')
        } finally {
            roleRequest.current = null
            if (!controller.signal.aborted) setChangingRoleId(null)
        }
    }

    return (
        <section className="app-panel mb-4" aria-label="Account administration">
            <h2 className="h4">Account administration</h2>
            <form onSubmit={(event) => void invite(event)} className="mb-3">
                <fieldset disabled={inviting}>
                    <legend className="h6">Invite a teammate</legend>
                    <div className="d-flex flex-wrap align-items-end gap-2">
                        <label className="mb-0">
                            Invitee email
                            <input name="email" type="email" className="form-control" required />
                        </label>
                        <label className="mb-0">
                            Invitation role
                            <select name="role" className="form-select" defaultValue="customer">
                                <option value="customer">Customer</option>
                                <option value="agent">Agent</option>
                            </select>
                        </label>
                        <button type="submit" className="btn btn-outline-light">
                            {inviting ? 'Creating…' : 'Create invitation'}
                        </button>
                    </div>
                </fieldset>
            </form>

            {inviteError && <p className="alert alert-danger" role="alert">{inviteError}</p>}
            {invitation && (
                <div className="mb-3">
                    <p role="status">Invitation created for {invitation.email}.</p>
                    <label className="d-block">
                        Invitation token
                        <input className="form-control" readOnly value={invitation.token} />
                    </label>
                    <p>
                        Share this single-use token privately with the invitee.
                        {' '}Expires {new Date(invitation.expires_at).toLocaleString()}.
                    </p>
                    <button type="button" className="btn btn-sm btn-outline-light"
                        onClick={() => setInvitation(null)}>
                        Hide token
                    </button>
                </div>
            )}

            <h3 className="h6">Organisation accounts</h3>
            <p>Changing a role signs that account out.</p>
            {roleMessage && <p role="status">{roleMessage}</p>}
            {roleError && <p className="alert alert-danger" role="alert">{roleError}</p>}
            {loading && <p role="status">Loading accounts…</p>}
            {listError && <p className="alert alert-danger" role="alert">{listError}</p>}
            {!loading && !listError && accounts.length === 0 && <p>No accounts on this page.</p>}
            {!loading && !listError && accounts.length > 0 && (
                <div className="table-responsive">
                    <table className="table table-dark">
                        <thead>
                            <tr>
                                <th scope="col">Account email</th>
                                <th scope="col">Role</th>
                                <th scope="col">Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            {accounts.slice(0, PAGE_SIZE).map((account) => (
                                <tr key={account.id}>
                                    <th scope="row">{account.email}</th>
                                    <td>{account.role}</td>
                                    <td>
                                        {account.role !== 'admin' && (
                                            <button
                                                type="button"
                                                className="btn btn-sm btn-outline-light"
                                                disabled={changingRoleId !== null}
                                                onClick={() => void changeRole(account)}
                                            >
                                                {changingRoleId === account.id
                                                    ? 'Saving…'
                                                    : account.role === 'agent'
                                                        ? 'Change to customer'
                                                        : 'Change to agent'}
                                            </button>
                                        )}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}

            <div className="d-flex flex-wrap gap-2">
                <button type="button" className="btn btn-sm btn-outline-light"
                    disabled={loading || page.offset === 0 || changingRoleId !== null}
                    onClick={() => loadPage(page.offset - PAGE_SIZE)}>
                    Previous accounts
                </button>
                <button type="button" className="btn btn-sm btn-outline-light"
                    disabled={loading || Boolean(listError) || accounts.length <= PAGE_SIZE}
                    onClick={() => loadPage(page.offset + PAGE_SIZE)}>
                    Next accounts
                </button>
                <button type="button" className="btn btn-sm btn-outline-light"
                    disabled={loading} onClick={() => loadPage(page.offset)}>
                    Refresh accounts
                </button>
            </div>
        </section>
    )
}