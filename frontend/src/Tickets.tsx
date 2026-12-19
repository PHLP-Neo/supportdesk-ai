import { useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { Ticket, TicketAssignee, TicketFilters, User } from './api'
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
    const [filters, setFilters] = useState<TicketFilters>({})
    const [assignees, setAssignees] = useState<TicketAssignee[]>([])
    const [assigneeError, setAssigneeError] = useState('')
    const isStaff = role === 'agent' || role === 'admin'
    const hasFilters = Object.values(filters).some(Boolean)

    useEffect(() => {
        let active = true

        api.listTickets(offset, PAGE_SIZE, filters)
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
    }, [offset, refresh, filters, onSessionExpired])

    useEffect(() => {
        if (!isStaff) return

        let active = true

        async function loadAssignees() {
            const pageSize = 100
            const options: TicketAssignee[] = []

            try {
                for (let start = 0; active; start += pageSize) {
                    const page = await api.listOrganisationTicketAssignees(start, pageSize)
                    options.push(...page)
                    if (page.length < pageSize) break
                }
                if (active) {
                    setAssignees(options)
                    setAssigneeError('')
                }
            } catch (requestError: unknown) {
                if (!active) return
                if (requestError instanceof ApiError && requestError.status === 401) {
                    onSessionExpired()
                    return
                }
                setAssigneeError('Unable to load assignees.')
            }
        }

        void loadAssignees()
        return () => {
            active = false
        }
    }, [isStaff, onSessionExpired])

    function loadPage(nextOffset: number) {
        setLoading(true)
        setError('')
        setOffset(nextOffset)
        setRefresh((value) => value + 1)
    }

    function applyFilters(nextFilters: TicketFilters) {
        setFilters(nextFilters)
        loadPage(0)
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
                    onUpdated={() => loadPage(offset)}
                    onSessionExpired={onSessionExpired}
                />
            )}
            <form
                className="app-panel mb-3"
                aria-label="Filter tickets"
                onSubmit={(event) => {
                    event.preventDefault()
                    const form = new FormData(event.currentTarget)
                    const assignee = form.get('assigned_to_id')

                    applyFilters({
                        q: String(form.get('q') ?? '').trim() || undefined,
                        status: (form.get('status') || undefined) as TicketFilters['status'],
                        priority: (form.get('priority') || undefined) as TicketFilters['priority'],
                        category: (form.get('category') || undefined) as TicketFilters['category'],
                        assigned_to_id: assignee ? Number(assignee) : undefined,
                    })
                }}
            >
                <div className="row g-3">
                    <label className="col-12 col-md-6">
                        Search tickets
                        <input name="q" type="search" maxLength={200} className="form-control" />
                    </label>
                    <label className="col-6 col-md-3">
                        Status
                        <select name="status" className="form-select">
                            <option value="">Any status</option>
                            <option value="open">Open</option>
                            <option value="in_progress">In progress</option>
                            <option value="resolved">Resolved</option>
                        </select>
                    </label>
                    <label className="col-6 col-md-3">
                        Priority
                        <select name="priority" className="form-select">
                            <option value="">Any priority</option>
                            <option value="low">Low</option>
                            <option value="normal">Normal</option>
                            <option value="high">High</option>
                            <option value="urgent">Urgent</option>
                        </select>
                    </label>
                    <label className="col-6 col-md-3">
                        Category
                        <select name="category" className="form-select">
                            <option value="">Any category</option>
                            <option value="bug">Bug</option>
                            <option value="feature">Feature</option>
                            <option value="question">Question</option>
                            <option value="documentation">Documentation</option>
                        </select>
                    </label>
                    {isStaff && (
                        <label className="col-6 col-md-5">
                            Assignee
                            <select name="assigned_to_id" className="form-select">
                                <option value="">Any assignee</option>
                                {assignees.map((assignee) => (
                                    <option key={assignee.id} value={assignee.id}>
                                        {assignee.email}
                                    </option>
                                ))}
                            </select>
                        </label>
                    )}
                </div>
                {isStaff && assigneeError && (
                    <p className="text-danger mt-2 mb-0" role="alert">{assigneeError}</p>
                )}
                <div className="d-flex flex-wrap gap-2 mt-3">
                    <button type="submit" className="btn btn-light">Apply filters</button>
                    <button
                        type="reset"
                        className="btn btn-outline-light"
                        onClick={() => applyFilters({})}
                    >
                        Clear filters
                    </button>
                </div>
            </form>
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
                <p className="app-panel text-body-secondary">
                    {hasFilters ? 'No tickets match these filters.' : 'No tickets on this page.'}
                </p>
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