import { useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { Ticket, User } from './api'
import CreateTicket from './CreateTicket'
import TicketDetail from './TicketDetail'


const PAGE_SIZE = 20

type TicketsProps = {
    role: User['role']
    onSessionExpired: () => void
    canUploadAttachments: boolean
}

export default function Tickets({
    role,
    canUploadAttachments,
    onSessionExpired,
}: TicketsProps) {
    const [tickets, setTickets] = useState<Ticket[]>([])
    const [offset, setOffset] = useState(0)
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')
    const [refresh, setRefresh] = useState(0)
    const [selectedTicketId, setSelectedTicketId] = useState<number | null>(null)

    useEffect(() => {
        let active = true

        api.listTickets(offset, PAGE_SIZE)
            .then((result) => {
                if (active) setTickets(result)
            })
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
                        : 'Unable to load tickets.',
                )
            })
            .finally(() => {
                if (active) setLoading(false)
            })

        return () => {
            active = false
        }
    }, [offset, refresh, onSessionExpired])

    function loadPage(nextOffset: number) {
        setLoading(true)
        setError('')
        setOffset(nextOffset)
        setRefresh((value) => value + 1)
    }

    function handleTicketUpdated(updated: Ticket) {
        setTickets((current) => current.map(
            (ticket) => ticket.id === updated.id
                ? updated
                : ticket,
        ))
    }

    return (
        <section>
            <h2 className="h4 mb-4">Tickets</h2>

            <CreateTicket
                onCreated={() => loadPage(0)}
                onSessionExpired={onSessionExpired}
            />

            {selectedTicketId !== null && (
                <TicketDetail
                    key={selectedTicketId}
                    ticketId={selectedTicketId}
                    role={role}
                    canUploadAttachments={canUploadAttachments}
                    onClose={() => setSelectedTicketId(null)}
                    onUpdated={handleTicketUpdated}
                    onSessionExpired={onSessionExpired}
                />
            )}

            <button
                type="button"
                className="btn btn-outline-light mb-3"
                disabled={loading}
                onClick={() => loadPage(offset)}
            >
                Refresh tickets
            </button>

            {loading ? (
                <p role="status">Loading tickets…</p>
            ) : error ? (
                <p className="alert alert-danger" role="alert">{error}</p>
            ) : tickets.length === 0 ? (
                <p className="app-panel text-body-secondary">No tickets on this page.</p>
            ) : (
                <ul className="list-unstyled d-grid gap-3">
                    {tickets.map((ticket) => (
                        <li key={ticket.id} className="app-panel">
                            <strong className="h6 d-block mb-3">
                                #{ticket.id}: {ticket.title}
                            </strong>

                            <p className="text-body-secondary mb-1">
                                Status: {ticket.status}
                            </p>

                            <p className="text-body-secondary mb-3">
                                Priority: {ticket.priority}
                            </p>

                            <button
                                type="button"
                                className="btn btn-outline-light btn-sm"
                                onClick={() => setSelectedTicketId(ticket.id)}
                            >
                                View details
                            </button>
                        </li>
                    ))}
                </ul>
            )}

            <nav 
                aria-label="Ticket pages"
                className="d-flex align-items-center flex-wrap gap-3 mt-4"
            >
                <button
                    type="button"
                    className="btn btn-outline-light"
                    disabled={loading || offset === 0}
                    onClick={() => loadPage(Math.max(0, offset - PAGE_SIZE))}
                >
                    Previous
                </button>

                <span> Page {Math.floor(offset / PAGE_SIZE) + 1} </span>

                <button
                    type="button"
                    className="btn btn-outline-light"
                    disabled={loading || Boolean(error) || tickets.length < PAGE_SIZE}
                    onClick={() => loadPage(offset + PAGE_SIZE)}
                >
                    Next
                </button>
            </nav>
        </section>
    )
}