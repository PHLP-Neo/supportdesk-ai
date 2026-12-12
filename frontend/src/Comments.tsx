import { useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { TicketComment, User } from './api'
import CreateComment from './CreateComment'

const PAGE_SIZE = 20

type CommentsProps = {
    ticketId: number
    role: User['role']
    onSessionExpired: () => void
}

export default function Comments({
    ticketId,
    role,
    onSessionExpired,
}: CommentsProps) {
    const [comments, setComments] = useState<TicketComment[]>([])
    const [offset, setOffset] = useState(0)
    const [refresh, setRefresh] = useState(0)
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')
    const isStaff = role === 'agent' || role === 'admin'

    useEffect(() => {
        let active = true

        api.listComments(ticketId, offset, PAGE_SIZE)
            .then((result) => {
                if (active) setComments(result)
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
                        : 'Unable to load conversation.',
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
            <h5 className="h6 mb-3">Conversation</h5>

                {isStaff && (
                    <p className="small text-body-secondary">
                        Internal notes are visible only to staff in your organisation.
                    </p>
                )}

                <CreateComment
                    ticketId={ticketId}
                    isStaff={isStaff}
                    onCreated={() => loadPage(offset)}
                    onSessionExpired={onSessionExpired}
                />

                <button
                    type="button"
                    className="btn btn-outline-light btn-sm mb-3"
                    disabled={loading}
                    onClick={() => loadPage(offset)}
                >
                    Refresh conversation
                </button>

                {loading ? (
                    <p role="status">Loading conversation…</p>
                ) : error ? (
                    <p className="alert alert-danger" role="alert">{error}</p>
                ) : comments.length === 0 ? (
                    <p className="text-body-secondary">No replies on this page.</p>
                ) : (
                    <ol className="list-unstyled d-grid gap-3">
                        {comments.map((comment) => (
                            <li key={comment.id} className="border rounded-3 p-3">
                                <div className="d-flex flex-wrap gap-2 mb-2">
                                    <span className="badge text-bg-secondary">
                                        {comment.is_internal ? 'Internal note' : 'Public reply'}
                                    </span>

                                    <time
                                        className="small text-body-secondary"
                                        dateTime={comment.created_at}
                                    >
                                        {new Date(comment.created_at).toLocaleString()}
                                    </time>
                                </div>

                                <p className="mb-0" style={{ whiteSpace: 'pre-wrap' }}>
                                    {comment.body}
                                </p>
                            </li>
                        ))}
                    </ol>
                )}

                <nav
                    aria-label="Conversation pages"
                    className="d-flex align-items-center flex-wrap gap-3 mt-3"
                >
                <button
                    type="button"
                    className="btn btn-outline-light btn-sm"
                    disabled={loading || offset === 0}
                    onClick={() => loadPage(Math.max(0, offset - PAGE_SIZE))}
                >
                    Previous replies
                </button>

                <span>Page {Math.floor(offset / PAGE_SIZE) + 1}</span>

                <button
                    type="button"
                    className="btn btn-outline-light btn-sm"
                    disabled={loading || Boolean(error) || comments.length < PAGE_SIZE}
                    onClick={() => loadPage(offset + PAGE_SIZE)}
                >
                    Next replies
                </button>
            </nav>
        </section>
    )
}