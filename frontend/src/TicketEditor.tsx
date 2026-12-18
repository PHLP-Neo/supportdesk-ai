import { useEffect, useState, useRef } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api'
import type {
    CategorySuggestion,
    Ticket,
    TicketAssignee,
    TicketCategory,
    TicketPriority,
    TicketStatus,
    TicketUpdate,
} from './api'

const PRIORITIES: TicketPriority[] = [
    'low',
    'normal',
    'high',
    'urgent',
]

const CATEGORIES: TicketCategory[] = [
    'bug',
    'feature',
    'question',
    'documentation',
]

const NEXT_STATUS: Record<TicketStatus, TicketStatus> = {
    open: 'in_progress',
    in_progress: 'resolved',
    resolved: 'open',
}

function displayLabel(value: string): string {
    return value.replaceAll('_', ' ')
}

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

    const [priority, setPriority] = useState<TicketPriority>(
        ticket.priority,
    )
    const [category, setCategory] = useState<TicketCategory | ''>(
        ticket.category ?? '',
    )
    const [status, setStatus] = useState<TicketStatus>(
        ticket.status,
    )

    const [loading, setLoading] = useState(true)
    const [busy, setBusy] = useState(false)
    const [suggesting, setSuggesting] = useState(false)
    const [suggestion, setSuggestion] = useState<CategorySuggestion | null>(null)
    const [error, setError] = useState('')
    const [conflict, setConflict] = useState(false)
    const suggestionRequest = useRef<AbortController | null>(null)

    useEffect(() => () => {
        suggestionRequest.current?.abort()
    }, [])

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

    const categoryValue = category === '' ? null : category
    const classificationJobId = suggestion?.job_id

    const unchanged = classificationJobId === undefined
        && assignedToId === ticket.assigned_to_id
        && priority === ticket.priority
        && categoryValue === ticket.category
        && status === ticket.status

    const currentAgentMissing = ticket.assigned_to_id !== null
        && !agents.some(
            (agent) => agent.id === ticket.assigned_to_id,
    )

    async function handleSuggestCategory() {
        if (loading || busy || suggesting || conflict || suggestionRequest.current) return

        const controller = new AbortController()
        suggestionRequest.current = controller
        setSuggesting(true)
        setError('')
        setSuggestion(null)

        try {
            const result = await api.suggestTicketCategory(ticket.id, controller.signal)
            if (controller.signal.aborted) return

            setCategory(result.category)
            setSuggestion(result)
        } catch (requestError: unknown) {
            if (controller.signal.aborted) return
            if (requestError instanceof ApiError && requestError.status === 401) {
                onSessionExpired()
                return
            }

            setError(
                requestError instanceof Error
                    ? requestError.message
                    : 'Unable to suggest a category.',
            )
        } finally {
            suggestionRequest.current = null
            if (!controller.signal.aborted) setSuggesting(false)
        }
    }

    async function handleSubmit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()

        if (loading || busy || suggesting || conflict || unchanged) return

        setBusy(true)
        setError('')

        try {
            const update: TicketUpdate = {
                version: ticket.version,
            }

            if (assignedToId !== ticket.assigned_to_id) {
                update.assigned_to_id = assignedToId
            }

            if (priority !== ticket.priority) {
                update.priority = priority
            }

            if (categoryValue !== ticket.category || classificationJobId !== undefined) {
                update.category = categoryValue
            }
            if (classificationJobId !== undefined) {
                update.classification_job_id = classificationJobId
            }

            if (status !== ticket.status) {
                update.status = status
            }

            const updated = await api.updateTicket(
                ticket.id,
                update,
            )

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
                <fieldset disabled={loading || busy || suggesting || conflict}>

                    <div className="mb-3">
                        <label
                            className="form-label"
                            htmlFor="ticket-priority"
                        >
                            Priority
                        </label>

                        <select
                            id="ticket-priority"
                            className="form-select"
                            value={priority}
                            onChange={(event) => setPriority(
                                event.target.value as TicketPriority,
                            )}
                        >
                            {PRIORITIES.map((value) => (
                                <option key={value} value={value}>
                                    {displayLabel(value)}
                                </option>
                            ))}
                        </select>
                    </div>

                    <div className="mb-3">
                        <label
                            className="form-label"
                            htmlFor="ticket-category"
                        >
                            Category
                        </label>

                        <select
                            id="ticket-category"
                            className="form-select"
                            value={category}
                            onChange={(event) => setCategory(
                                event.target.value as TicketCategory | '',
                            )}
                        >
                            <option value="">Not classified</option>

                            {CATEGORIES.map((value) => (
                                <option key={value} value={value}>
                                    {displayLabel(value)}
                                </option>
                            ))}
                        </select>
                        <button
                            type="button"
                            className="btn btn-outline-light btn-sm mt-2"
                            onClick={handleSuggestCategory}
                        >
                            {suggesting ? 'Suggesting…' : 'Suggest category'}
                        </button>

                        {suggestion && (
                            <p className="small text-body-secondary mt-2 mb-0" role="status">
                                Suggested {displayLabel(suggestion.category)}
                                {' · '}
                                {suggestion.model_version}
                            </p>
                        )}
                    </div>

                    <div className="mb-3">
                        <label
                            className="form-label"
                            htmlFor="ticket-status"
                        >
                            Status
                        </label>

                        <select
                            id="ticket-status"
                            className="form-select"
                            value={status}
                            onChange={(event) => setStatus(
                                event.target.value as TicketStatus,
                            )}
                        >
                            <option value={ticket.status}>
                                {displayLabel(ticket.status)}
                            </option>

                            <option value={NEXT_STATUS[ticket.status]}>
                                {displayLabel(NEXT_STATUS[ticket.status])}
                            </option>
                        </select>
                    </div>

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