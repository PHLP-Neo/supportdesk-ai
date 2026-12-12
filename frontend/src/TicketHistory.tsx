import { useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { TicketAuditEvent } from './api'

const PAGE_SIZE = 20

const FIELD_LABELS: Record<string, string> = {
    priority: 'Priority',
    category: 'Category',
    status: 'Status',
    assigned_to_id: 'Assigned agent',
}

type TicketHistoryProps = {
    ticketId: number
    onSessionExpired: () => void
}

function displayValue(value: string | number | null): string {
    if (value === null) return 'Not set'
    return String(value).replaceAll('_', ' ')
}

export default function TicketHistory({
    ticketId,
    onSessionExpired,
}: TicketHistoryProps) {
    const [events, setEvents] = useState<TicketAuditEvent[]>([])
    const [offset, setOffset] = useState(0)
    const [refresh, setRefresh] = useState(0)
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')

    useEffect(() => {
        let active = true

        api.listTicketHistory(ticketId, offset, PAGE_SIZE)
            .then((result) => {
                if (active) setEvents(result)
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
                        : 'Unable to load ticket history.',
                )
            })
            .finally(() => {
                if (active) setLoading(false)
            })

        return () => {
            active = false
        }
    }, [ticketId, offset, refresh, onSessionExpired])

    function loadPage(nextOffset: number) {
        setLoading(true)
        setError('')
        setOffset(nextOffset)
        setRefresh((value) => value + 1)
    }

    return (
        <section className="border-top pt-4 mt-4">
            <h5 className="h6 mb-3">Change history</h5>

            <button
                type="button"
                className="btn btn-outline-light btn-sm mb-3"
                disabled={loading}
                onClick={() => loadPage(offset)}
            >
                Refresh history
            </button>

            {loading ? (
                <p role="status">Loading history…</p>
            ) : error ? (
                <p className="alert alert-danger" role="alert">
                    {error}
                </p>
            ) : events.length === 0 ? (
                <p className="text-body-secondary">
                    No changes on this page.
                </p>
            ) : (
                <ol className="list-unstyled d-grid gap-3">
                    {events.map((event) => (
                        <li
                            key={event.id}
                            className="border rounded p-3"
                        >
                            <p className="small text-body-secondary mb-2">
                                Updated by user #{event.actor_id}
                                {' · '}
                                <time dateTime={event.created_at}>
                                    {new Date(event.created_at).toLocaleString()}
                                </time>
                            </p>

                            <ul className="mb-0">
                                {Object.entries(event.changes).map(
                                    ([field, change]) => (
                                        <li key={field}>
                                            {FIELD_LABELS[field] ?? field}
                                            {': '}
                                            {displayValue(change.before)}
                                            {' → '}
                                            {displayValue(change.after)}
                                        </li>
                                    ),
                                )}
                            </ul>
                        </li>
                    ))}
                </ol>
            )}

            <nav
                aria-label="Ticket history pages"
                className="d-flex align-items-center gap-3 mt-3"
            >
                <button
                    type="button"
                    className="btn btn-outline-light btn-sm"
                    disabled={loading || offset === 0}
                    onClick={() => loadPage(
                        Math.max(0, offset - PAGE_SIZE),
                    )}
                >
                    Previous
                </button>

                <span>Page {offset / PAGE_SIZE + 1}</span>

                <button
                    type="button"
                    className="btn btn-outline-light btn-sm"
                    disabled={loading || events.length < PAGE_SIZE}
                    onClick={() => loadPage(offset + PAGE_SIZE)}
                >
                    Next
                </button>
            </nav>
        </section>
    )
}