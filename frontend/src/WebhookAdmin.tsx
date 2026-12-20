import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api'
import type { ResolutionWebhookSettings } from './api'

export default function WebhookAdmin({ onSessionExpired }: {
    onSessionExpired: () => void
}) {
    const [settings, setSettings] = useState<ResolutionWebhookSettings | null>(null)
    const [destination, setDestination] = useState('')
    const [saving, setSaving] = useState(false)
    const [message, setMessage] = useState('')
    const [error, setError] = useState('')
    const saveRequest = useRef<AbortController | null>(null)

    useEffect(() => {
        const controller = new AbortController()
        api.resolutionWebhookSettings(controller.signal)
            .then((result) => {
                if (controller.signal.aborted) return
                setSettings(result)
                setDestination(result.destination ?? '')
            })
            .catch((failure: unknown) => {
                if (controller.signal.aborted) return
                if (failure instanceof ApiError && failure.status === 401) {
                    onSessionExpired()
                    return
                }
                setError('Unable to load webhook settings.')
            })

        return () => {
            controller.abort()
            saveRequest.current?.abort()
        }
    }, [onSessionExpired])

    async function save(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        if (!settings || saveRequest.current) return

        const controller = new AbortController()
        saveRequest.current = controller
        setSaving(true)
        setMessage('')
        setError('')

        try {
            const result = await api.updateResolutionWebhook(
                destination || null, controller.signal,
            )
            if (controller.signal.aborted) return
            setSettings(result)
            setDestination(result.destination ?? '')
            setMessage(result.destination ? 'Resolution webhook enabled.' : 'Resolution webhook disabled.')
        } catch (failure: unknown) {
            if (controller.signal.aborted) return
            if (failure instanceof ApiError && failure.status === 401) {
                onSessionExpired()
                return
            }
            setError(failure instanceof Error ? failure.message : 'Unable to save webhook settings.')
        } finally {
            saveRequest.current = null
            if (!controller.signal.aborted) setSaving(false)
        }
    }

    const savedDestinationUnavailable = settings?.destination != null
        && !settings.approved_destinations.some((choice) => choice.id === settings.destination)

    return (
        <section className="app-panel mb-4" aria-label="Resolution webhook">
            <h2 className="h4">Resolution webhook</h2>
            {!settings && !error && <p role="status">Loading webhook settings…</p>}
            {error && <p className="alert alert-danger" role="alert">{error}</p>}
            {message && <p role="status">{message}</p>}

            {settings && (
                <form onSubmit={(event) => void save(event)}>
                    {settings.approved_destinations.length === 0 && (
                        <p>No approved receiver is configured on this deployment.</p>
                    )}
                    <div className="d-flex flex-wrap align-items-end gap-2">
                        <div>
                            <label htmlFor="resolution-webhook-destination" className="form-label">
                                Webhook destination
                            </label>
                            <select
                                id="resolution-webhook-destination"
                                className="form-select"
                                value={destination}
                                disabled={saving}
                                onChange={(event) => {
                                    setDestination(event.target.value)
                                    setMessage('')
                                }}
                            >
                                <option value="">Off</option>
                                {savedDestinationUnavailable && (
                                    <option value={settings.destination ?? ''} disabled>
                                        Previously selected receiver is unavailable
                                    </option>
                                )}
                                {settings.approved_destinations.map((choice) => (
                                    <option key={choice.id} value={choice.id}>{choice.label}</option>
                                ))}
                            </select>
                        </div>
                        <button
                            type="submit"
                            className="btn btn-outline-light"
                            disabled={saving || destination === (settings.destination ?? '')}
                        >
                            {saving ? 'Saving…' : 'Save webhook settings'}
                        </button>
                    </div>
                </form>
            )}
        </section>
    )
}