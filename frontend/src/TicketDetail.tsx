import { useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { Ticket, User } from './api'
import Comments from './Comments'
import TicketHistory from './TicketHistory'
import TicketEditor from './TicketEditor'
import Attachments from './Attachments'
import TicketKnowledgeSearch from './TicketKnowledgeSearch'

type TicketDetailProps = {
    ticketId: number
    role: User['role']
    onClose: () => void
    onUpdated: (ticket: Ticket) => void
    onSessionExpired: () => void
    canUploadAttachments: boolean
}

export default function TicketDetail({
    ticketId,
    role,
    onClose,
    onUpdated,
    canUploadAttachments,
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

    function handleUpdated(updated: Ticket) {
        setTicket(updated)
        onUpdated(updated)
    }

    return (
        <section aria-label="Ticket details" className="app-panel my-4">
            <h3 className="h5 mb-3">Ticket details</h3>

            <button
                type="button"
                className="btn btn-outline-light btn-sm mb-3"
                onClick={onClose}
            >
                Close details
            </button>

            {loading ? (
                <p role="status">Loading ticket…</p>
            ) : error ? (
                <p className="alert alert-danger" role="alert">{error}</p>
            ) : ticket ? (
                <>
                    <h4 className="h5 mt-3">
                        #{ticket.id}: {ticket.title}
                    </h4>

                    <p style={{ whiteSpace: 'pre-wrap' }}>
                        {ticket.description}
                    </p>

                    <dl className="row mb-0">
                        <dt className="col-sm-3 text-body-secondary">
                            Status
                        </dt>

                        <dd className="col-sm-9">
                            {ticket.status}
                        </dd>

                        <dt className="col-sm-3 text-body-secondary">
                            Priority
                        </dt>

                        <dd className="col-sm-9">
                            {ticket.priority}
                        </dd>

                        <dt className="col-sm-3 text-body-secondary">
                            Category
                        </dt>

                        <dd className="col-sm-9">
                            {ticket.category ?? 'Not classified'}
                        </dd>

                        <dt className="col-sm-3 text-body-secondary">
                            Created
                        </dt>

                        <dd className="col-sm-9">
                            <time dateTime={ticket.created_at}>
                                {new Date(ticket.created_at).toLocaleString()}
                            </time>
                        </dd>
                        {(role === 'agent' || role === 'admin') && (
                            <TicketEditor
                                key={`${ticket.id}-${ticket.version}`}
                                ticket={ticket}
                                onUpdated={handleUpdated}
                                onSessionExpired={onSessionExpired}
                            />
                        )}
                    </dl>

                    {(role === 'agent' || role === 'admin') && (
                        <TicketKnowledgeSearch
                            key={`knowledge-${ticket.id}`}
                            ticketId={ticket.id}
                            onSessionExpired={onSessionExpired}
                        />
                    )}

                    <Attachments
                        key={`attachments-${ticket.id}`}
                        ticketId={ticket.id}
                        canUploadAttachments={canUploadAttachments}
                        onSessionExpired={onSessionExpired}
                    />

                    <Comments
                        key={ticket.id}
                        ticketId={ticket.id}
                        role={role}
                        onSessionExpired={onSessionExpired}
                    />
                    <TicketHistory
                        key={`${ticket.id}-${ticket.version}`}
                        ticketId={ticket.id}
                        onSessionExpired={onSessionExpired}
                    />
                </>
            ) : null}
        </section>
    )
}