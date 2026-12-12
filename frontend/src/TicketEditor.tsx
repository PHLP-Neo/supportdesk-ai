import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api'
import type { Ticket, TicketAssignee } from './api'

type TicketEditorProps = {
    ticket: Ticket
    onUpdated: (ticket: Ticket) => void
    onSessionExpired: () => void
}

export default function TicketEditor({
    ticket,
    onUpdated,
    onSessionExpired,
}: TicketEditorProps) {
    const [agents, setAgents] = useState<TicketAssignee[]>([])
    const [assignedTo, setAssignedTo] = useState(
        ticket.assigned_to_id === null
            ? ''
            : String(ticket.assigned_to_id),
    )
    const [loading, setLoading] = useState(true)
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState('')
    const [conflict, setConflict] = useState(false)

    useEffect(() => {
        let active = true

        async function loadAgents() {
            const results: TicketAssignee[] = []
            const pageSize = 100
            let offset = 0

            while (active) {
                const page = await api.listTicketAssignees(
                    ticket.id,
                    offset,
                    pageSize,
                )

                if (!active) return

                results.push(...page)

                if (page.length < pageSize) {
                    setAgents(results)
                    return
                }

                offset += pageSize
            }
        }

        loadAgents()
            .catch((requestError: unknown) => {
                if (!active) return

                if (
                    requestError instanceof ApiError
                    && requestError.status === 401
                ) {
                    onSessionExpired()
                    return
                }

                setError(
                    requestError instanceof Error
                        ? requestError.message
                        : 'Unable to load eligible agents.',
                )
            })
            .finally(() => {
                if (active) setLoading(false)
            })

        return () => {
            active = false
        }
    }, [ticket.id, onSessionExpired])

    const assignedToId = assignedTo === ''
        ? null
        : Number(assignedTo)

    const unchanged = assignedToId === ticket.assigned_to_id

    const currentAgentMissing = ticket.assigned_to_id !== null
        && !agents.some(
            (agent) => agent.id === ticket.assigned_to_id,
        )

    async function handleSubmit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()

        if (loading || busy || conflict || unchanged) return

        setBusy(true)
        setError('')

        try {
            const updated = await api.updateTicket(ticket.id, {
                version: ticket.version,
                assigned_to_id: assignedToId,
            })

            onUpdated(updated)
        } catch (requestError: unknown) {
            if (requestError instanceof ApiError) {
                if (requestError.status === 401) {
                    onSessionExpired()
                    return
                }

                if (requestError.status === 409) {
                    setConflict(true)
                    setError(
                        'Someone else updated this ticket. '
                        + 'Close and reopen its details to load the latest '
                        + 'version before trying again.',
                    )
                    return
                }
            }

            setError(
                requestError instanceof Error
                    ? requestError.message
                    : 'Unable to update ticket.',
            )
        } finally {
            setBusy(false)
        }
    }

    return (
        <section className="border-top pt-4 mt-4">
            <h5 className="h6 mb-3">Manage ticket</h5>

            {loading && (
                <p role="status">Loading eligible agents…</p>
            )}

            {error && (
                <p className="alert alert-danger" role="alert">
                    {error}
                </p>
            )}

            <form onSubmit={handleSubmit}>
                <fieldset disabled={loading || busy || conflict}>
                    <div className="mb-3">
                        <label
                            className="form-label"
                            htmlFor="ticket-assignee"
                        >
                            Assigned agent
                        </label>

                        <select
                            id="ticket-assignee"
                            className="form-select"
                            value={assignedTo}
                            onChange={(event) => {
                                setAssignedTo(event.target.value)
                            }}
                        >
                            <option value="">Unassigned</option>

                            {currentAgentMissing && (
                                <option
                                    value={String(ticket.assigned_to_id)}
                                    disabled
                                >
                                    Current agent unavailable
                                </option>
                            )}

                            {agents.map((agent) => (
                                <option
                                    key={agent.id}
                                    value={String(agent.id)}
                                >
                                    {agent.email}
                                </option>
                            ))}
                        </select>
                    </div>

                    <button
                        type="submit"
                        className="btn btn-light"
                        disabled={unchanged}
                    >
                        {busy ? 'Saving…' : 'Save changes'}
                    </button>
                </fieldset>
            </form>
        </section>
    )
}