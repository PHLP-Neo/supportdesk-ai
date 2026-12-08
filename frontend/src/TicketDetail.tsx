import { useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { Ticket } from './api'

type TicketDetailProps = {
    ticketId: number
    onClose: () => void
    onSessionExpired: () => void
}

export default function TicketDetail({
    ticketId,
    onClose,
    onSessionExpired,
}: TicketDetailProps) {
    const [ticket, setTicket] = useState<Ticket | null>(null)
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')

    useEffect(() => {
        let active = true

        api.getTicket(ticketId)
            .then((result) => {
                if (active) setTicket(result)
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
                        : 'Unable to load ticket.',
                )
            })
            .finally(() => {
                if (active) setLoading(false)
            })

        return () => {
            active = false
        }
    }, [ticketId, onSessionExpired])

    return (
        <section aria-label="Ticket details">
            <h3>Ticket details</h3>

            <button type="button" onClick={onClose}>
                Close details
            </button>

            {loading ? (
                <p role="status">Loading ticket…</p>
            ) : error ? (
                <p role="alert">{error}</p>
            ) : ticket ? (
                <>
                    <h4>#{ticket.id}: {ticket.title}</h4>

                    <p style={{ whiteSpace: 'pre-wrap' }}>
                        {ticket.description}
                    </p>

                    <dl>
                        <dt>Status</dt>
                        <dd>{ticket.status}</dd>

                        <dt>Priority</dt>
                        <dd>{ticket.priority}</dd>

                        <dt>Category</dt>
                        <dd>{ticket.category ?? 'Not classified'}</dd>

                        <dt>Created</dt>
                        <dd>
                            <time dateTime={ticket.created_at}>
                                {new Date(ticket.created_at).toLocaleString()}
                            </time>
                        </dd>
                    </dl>
                </>
            ) : null}
        </section>
    )
}