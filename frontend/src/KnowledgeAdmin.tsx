import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api'

export default function KnowledgeAdmin({ onSessionExpired }: {
    onSessionExpired: () => void
}) {
    const [enabled, setEnabled] = useState(false)
    const [productVersion, setProductVersion] = useState('')
    const [busy, setBusy] = useState(false)
    const [message, setMessage] = useState('')
    const [error, setError] = useState('')
    const [sourceKey, setSourceKey] = useState('')
    const operation = useRef<AbortController | null>(null)

    useEffect(() => {
        const controller = new AbortController()
        api.knowledgeJobsStatus(controller.signal)
            .then(({ enabled: available }) => {
                if (!controller.signal.aborted) setEnabled(available)
            })
            .catch((failure: unknown) => {
                if (controller.signal.aborted) return
                if (failure instanceof ApiError && failure.status === 401) {
                    onSessionExpired()
                    return
                }
                setError('Unable to load knowledge administration.')
            })

        return () => {
            controller.abort()
            operation.current?.abort()
        }
    }, [onSessionExpired])

    async function run(action: (signal: AbortSignal) => Promise<string>) {
        if (operation.current) return

        const controller = new AbortController()
        operation.current = controller
        setBusy(true)
        setMessage('')
        setError('')

        try {
            const result = await action(controller.signal)
            if (!controller.signal.aborted) setMessage(result)
        } catch (failure: unknown) {
            if (controller.signal.aborted) return
            if (failure instanceof ApiError && failure.status === 401) {
                onSessionExpired()
                return
            }
            setError(failure instanceof Error ? failure.message : 'Knowledge action failed.')
        } finally {
            operation.current = null
            if (!controller.signal.aborted) setBusy(false)
        }
    }

    function handleImport(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        const fields = new FormData(event.currentTarget)

        void run(async (signal) => {
            const jobId = await api.importKnowledgeDocument({
                product_version: productVersion.trim(),
                source_key: String(fields.get('source_key') ?? '').trim(),
                title: String(fields.get('title') ?? '').trim(),
                source_url: String(fields.get('source_url') ?? '').trim(),
                content: String(fields.get('content') ?? ''),
            }, signal)
            return `Import job #${jobId} completed. Publish the version to update search.`
        })
    }

    function handlePublish() {
        const version = productVersion.trim()
        if (!version) return

        void run(async (signal) => {
            const publication = await api.publishKnowledge(version, signal)
            return `Published snapshot #${publication.publication_id} for ${publication.product_version}.`
        })
    }

    function handleRetire() {
        const version = productVersion.trim()
        const key = sourceKey.trim()
        if (!version || !key) return
        if (!window.confirm(`Retire "${key}" from "${version}"? It will disappear from knowledge search immediately.`)) {
            return
        }

        void run(async (signal) => {
            await api.retireKnowledgeSource(version, key, signal)
            return `Retired ${key} from ${version}.`
        })
    }

    if (!enabled) {
        return error ? <p className="alert alert-danger" role="alert">{error}</p> : null
    }

    return (
        <section className="app-panel mb-4" aria-label="Knowledge administration">
            <h2 className="h4">Knowledge administration</h2>
            <form onSubmit={handleImport}>
                <fieldset disabled={busy}>
                    <label className="form-label d-block">
                        Product version
                        <input
                            className="form-control"
                            value={productVersion}
                            onChange={(event) => setProductVersion(event.target.value)}
                            maxLength={100}
                            required
                        />
                    </label>
                    <label className="form-label d-block">
                        Source key
                        <input
                            name="source_key"
                            className="form-control"
                            value={sourceKey}
                            onChange={(event) => setSourceKey(event.target.value)}
                            maxLength={300}
                            required
                        />
                    </label>
                    <label className="form-label d-block">
                        Document title
                        <input name="title" className="form-control" maxLength={200} required />
                    </label>
                    <label className="form-label d-block">
                        Source URL
                        <input name="source_url" type="url" className="form-control" required />
                    </label>
                    <label className="form-label d-block">
                        Document text
                        <textarea name="content" className="form-control" rows={4} required />
                    </label>
                    <button className="btn btn-light me-2" type="submit">
                        Stage document
                    </button>
                    <button
                        className="btn btn-outline-light"
                        type="button"
                        disabled={!productVersion.trim()}
                        onClick={handlePublish}
                    >
                        Publish version
                    </button>
                    <button
                        className="btn btn-outline-danger ms-2"
                        type="button"
                        disabled={!productVersion.trim() || !sourceKey.trim()}
                        onClick={handleRetire}
                    >
                        Retire source
                    </button>
                </fieldset>
            </form>
            {busy && <p className="mt-3" role="status">Working…</p>}
            {message && <p className="mt-3" role="status">{message}</p>}
            {error && <p className="alert alert-danger mt-3" role="alert">{error}</p>}
        </section>
    )
}