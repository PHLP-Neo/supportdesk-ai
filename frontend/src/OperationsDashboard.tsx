import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api'
import type { OperationsDurations, OperationsSummary } from './api'

function defaultWindow() {
    const now = Date.now()
    return {
        start: new Date(now - 6 * 86_400_000).toISOString().slice(0, 10),
        end: new Date(now).toISOString().slice(0, 10),
    }
}

function formatMedian(seconds: number | null) {
    return seconds === null ? 'No completed events' : `${(seconds / 60).toFixed(1)} min`
}

export default function OperationsDashboard({ onSessionExpired }: {
    onSessionExpired: () => void
}) {
    const [window, setWindow] = useState(defaultWindow)
    const [result, setResult] = useState<{
        summary: OperationsSummary
        durations: OperationsDurations
    } | null>(null)
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')

    useEffect(() => {
        const controller = new AbortController()
        Promise.all([
            api.operationsSummary(controller.signal),
            api.operationsDurations(window.start, window.end, controller.signal),
        ])
            .then(([summary, durations]) => {
                if (!controller.signal.aborted) setResult({ summary, durations })
            })
            .catch((failure: unknown) => {
                if (controller.signal.aborted) return
                if (failure instanceof ApiError && failure.status === 401) {
                    onSessionExpired()
                    return
                }
                setError(failure instanceof Error ? failure.message : 'Unable to load operations.')
            })
            .finally(() => {
                if (!controller.signal.aborted) setLoading(false)
            })

        return () => controller.abort()
    }, [window, onSessionExpired])

    function applyWindow(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        const fields = new FormData(event.currentTarget)
        const start = String(fields.get('start') ?? '')
        const end = String(fields.get('end') ?? '')
        if (start > end) {
            setError('Start date must be on or before end date.')
            return
        }

        setError('')
        setLoading(true)
        setWindow({ start, end })
    }

    return (
        <section className="app-panel mb-4" aria-label="Operations dashboard">
            <h2 className="h4">Operations dashboard</h2>

            {result && (
                <>
                    <h3 className="h6">Current unresolved tickets</h3>
                    <p>
                        Open: {result.summary.open_by_status.open}
                        {' · '}In progress: {result.summary.open_by_status.in_progress}
                    </p>
                    <p>
                        Low: {result.summary.open_by_priority.low}
                        {' · '}Normal: {result.summary.open_by_priority.normal}
                        {' · '}High: {result.summary.open_by_priority.high}
                        {' · '}Urgent: {result.summary.open_by_priority.urgent}
                    </p>
                </>
            )}

            <h3 className="h6">Response and resolution times</h3>
            <form className="d-flex flex-wrap align-items-end gap-2 mb-3" onSubmit={applyWindow}>
                <label className="mb-0">
                    Start date (UTC)
                    <input className="form-control" type="date" name="start"
                        defaultValue={window.start} required />
                </label>
                <label className="mb-0">
                    End date (UTC)
                    <input className="form-control" type="date" name="end"
                        defaultValue={window.end} required />
                </label>
                <button className="btn btn-outline-light" type="submit" disabled={loading}>
                    Apply dates
                </button>
            </form>

            {loading && <p role="status">Loading operations…</p>}
            {error && <p className="alert alert-danger" role="alert">{error}</p>}

            {!loading && !error && result && (
                <>
                    <p>
                        Tickets created from {result.durations.start_date}
                        {' to '}{result.durations.end_date} UTC: {result.durations.ticket_count}
                    </p>
                    <dl className="mb-0">
                        <dt>Median time to first public agent reply</dt>
                        <dd>
                            {formatMedian(result.durations.first_reply_median_seconds)}
                            {' · '}{result.durations.without_first_reply} without a reply
                        </dd>
                        <dt>Median time to first resolution</dt>
                        <dd>
                            {formatMedian(result.durations.resolution_median_seconds)}
                            {' · '}{result.durations.without_resolution} without a resolution
                        </dd>
                    </dl>
                </>
            )}
        </section>
    )
}