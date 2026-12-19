import { useEffect, useState, useRef } from 'react'
import { api, ApiError } from './api'
import type { AdminJob } from './api'

type StateFilter = AdminJob['state'] | ''

const PAGE_SIZE = 20

export default function JobAdmin({ onSessionExpired }: {
    onSessionExpired: () => void
}) {
    const [page, setPage] = useState<{ state: StateFilter; offset: number }>({
        state: '',
        offset: 0,
    })
    const [jobs, setJobs] = useState<AdminJob[]>([])
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')
    const [retryingId, setRetryingId] = useState<number | null>(null)
    const [retryMessage, setRetryMessage] = useState('')
    const [retryError, setRetryError] = useState('')
    const retryOperation = useRef<AbortController | null>(null)

    useEffect(() => () => {
        retryOperation.current?.abort()
    }, [])

    useEffect(() => {
        const controller = new AbortController()

        api.listJobs(page.state, PAGE_SIZE + 1, page.offset, controller.signal)
            .then((result) => {
                if (!controller.signal.aborted) setJobs(result)
            })
            .catch((failure: unknown) => {
                if (controller.signal.aborted) return
                if (failure instanceof ApiError && failure.status === 401) {
                    onSessionExpired()
                    return
                }
                setError('Unable to load background jobs.')
            })
            .finally(() => {
                if (!controller.signal.aborted) setLoading(false)
            })

        return () => controller.abort()
    }, [page, onSessionExpired])

    function loadPage(state: StateFilter, offset: number) {
        setError('')
        setLoading(true)
        setPage({ state, offset })
    }

    async function retryJob(jobId: number) {
        if (retryOperation.current) return

        const controller = new AbortController()
        retryOperation.current = controller
        setRetryingId(jobId)
        setRetryMessage('')
        setRetryError('')

        try {
            const job = await api.retryJob(jobId, controller.signal)
            if (controller.signal.aborted) return
            setRetryMessage(`Job #${job.id} queued for retry.`)
            loadPage(page.state, 0)
        } catch (failure: unknown) {
            if (controller.signal.aborted) return
            if (failure instanceof ApiError && failure.status === 401) {
                onSessionExpired()
                return
            }
            setRetryError(failure instanceof Error ? failure.message : 'Unable to retry job.')
        } finally {
            retryOperation.current = null
            if (!controller.signal.aborted) setRetryingId(null)
        }
    }

    return (
        <section className="app-panel mb-4" aria-label="Background jobs">
            <h2 className="h4">Background jobs</h2>
            <div className="d-flex flex-wrap align-items-end gap-2 mb-3">
                <label className="mb-0">
                    Job status
                    <select
                        className="form-select"
                        value={page.state}
                        onChange={(event) => loadPage(event.target.value as StateFilter, 0)}
                        disabled={retryingId !== null}
                    >
                        <option value="">All statuses</option>
                        <option value="queued">Queued</option>
                        <option value="running">Running</option>
                        <option value="succeeded">Succeeded</option>
                        <option value="failed">Failed</option>
                    </select>
                </label>
                <button
                    type="button"
                    className="btn btn-outline-light"
                    disabled={loading || retryingId !== null}
                    onClick={() => loadPage(page.state, page.offset)}
                >
                    Refresh jobs
                </button>
            </div>

            {loading && <p role="status">Loading jobs…</p>}
            {retryMessage && <p role="status">{retryMessage}</p>}
            {retryError && <p className="alert alert-danger" role="alert">{retryError}</p>}
            {error && <p className="alert alert-danger" role="alert">{error}</p>}
            {!loading && !error && jobs.length === 0 && <p>No jobs match this filter.</p>}
            {!loading && !error && jobs.length > 0 && (
                <div className="table-responsive">
                    <table className="table table-dark">
                        <thead>
                            <tr>
                                <th scope="col">Job</th>
                                <th scope="col">Type</th>
                                <th scope="col">Ticket</th>
                                <th scope="col">Status</th>
                                <th scope="col">Attempts</th>
                                <th scope="col">Manual retries</th>
                                <th scope="col">Error</th>
                                <th scope="col">Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            {jobs.slice(0, PAGE_SIZE).map((job) => (
                                <tr key={job.id}>
                                    <th scope="row">#{job.id}</th>
                                    <td>{job.kind}</td>
                                    <td>{job.ticket_id === null ? '—' : `#${job.ticket_id}`}</td>
                                    <td>{job.state}</td>
                                    <td>{job.attempts}</td>
                                    <td>{job.manual_retries}</td>
                                    <td>{job.error_code ?? '—'}</td>
                                    <td>
                                        {job.state === 'failed' && (
                                            <button
                                                type="button"
                                                className="btn btn-sm btn-outline-light"
                                                disabled={retryingId !== null}
                                                onClick={() => void retryJob(job.id)}
                                            >
                                                {retryingId === job.id ? 'Retrying…' : 'Retry'}
                                            </button>
                                        )}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
            <div className="d-flex align-items-center gap-2">
                <button
                    type="button"
                    className="btn btn-sm btn-outline-light"
                    disabled={loading || page.offset === 0 || retryingId !== null}
                    onClick={() => loadPage(page.state, page.offset - PAGE_SIZE)}
                >
                    Previous jobs
                </button>
                <span>Page {page.offset / PAGE_SIZE + 1}</span>
                <button
                    type="button"
                    className="btn btn-sm btn-outline-light"
                    disabled={loading || Boolean(error) || jobs.length <= PAGE_SIZE || retryingId !== null}
                    onClick={() => loadPage(page.state, page.offset + PAGE_SIZE)}
                >
                    Next jobs
                </button>
            </div>
        </section>
    )
}