import { useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { Ticket } from './api'
import CreateTicket from './CreateTicket'
import TicketDetail from './TicketDetail'


const PAGE_SIZE = 20

type TicketsProps = {
    onSessionExpired: () => void
}

export default function Tickets({ onSessionExpired }: TicketsProps) {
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

    return (
        <section>
            <h2>Tickets</h2>

            <CreateTicket
                onCreated={() => loadPage(0)}
                onSessionExpired={onSessionExpired}
            />

            {selectedTicketId !== null && (
                <TicketDetail
                    key={selectedTicketId}
                    ticketId={selectedTicketId}
                    onClose={() => setSelectedTicketId(null)}
                    onSessionExpired={onSessionExpired}
                />
            )}

            <button
                type="button"
                disabled={loading}
                onClick={() => loadPage(offset)}
            >
                Refresh tickets
            </button>

            {loading ? (
                <p role="status">Loading tickets…</p>
            ) : error ? (
                <p role="alert">{error}</p>
            ) : tickets.length === 0 ? (
                <p>No tickets on this page.</p>
            ) : (
                <ul>
                    {tickets.map((ticket) => (
                        <li key={ticket.id}>
                            <strong>#{ticket.id}: {ticket.title}</strong>
                            <p>Status: {ticket.status}</p>
                            <p>Priority: {ticket.priority}</p>
                            <button
                                type="button"
                                onClick={() => setSelectedTicketId(ticket.id)}
                            >
                                View details
                            </button>
                        </li>
                    ))}
                </ul>
            )}

            <nav aria-label="Ticket pages">
                <button
                    type="button"
                    disabled={loading || offset === 0}
                    onClick={() => loadPage(Math.max(0, offset - PAGE_SIZE))}
                >
                    Previous
                </button>

                <span> Page {Math.floor(offset / PAGE_SIZE) + 1} </span>

                <button
                    type="button"
                    disabled={loading || Boolean(error) || tickets.length < PAGE_SIZE}
                    onClick={() => loadPage(offset + PAGE_SIZE)}
                >
                    Next
                </button>
            </nav>
        </section>
    )
}