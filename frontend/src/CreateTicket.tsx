import { useState } from 'react'
import { api, ApiError } from './api'

type CreateTicketProps = {
    onCreated: () => void
    onSessionExpired: () => void
}

export default function CreateTicket({
    onCreated,
    onSessionExpired,
}: CreateTicketProps) {
    const [title, setTitle] = useState('')
    const [description, setDescription] = useState('')
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState('')
    const [success, setSuccess] = useState('')

    async function handleSubmit() {
        if (busy) return

        setError('')
        setSuccess('')

        if (!title.trim() || !description.trim()) {
            setError('Enter a title and description.')
            return
        }

        setBusy(true)

        try {
            const ticket = await api.createTicket({
                title: title.trim(),
                description: description.trim(),
            })

            setTitle('')
            setDescription('')
            setSuccess(`Ticket #${ticket.id} created.`)
            onCreated()
        } catch (requestError) {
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
                    : 'Unable to create ticket.',
            )
        } finally {
            setBusy(false)
        }
    }

    return (
        <form
            className="app-panel my-4"
            onSubmit={(event) => {
                event.preventDefault()
                void handleSubmit()
            }}
        >
            <h3 className="h5 mb-4">Create a ticket</h3>

            {error && <p className="alert alert-danger" role="alert">{error}</p>}
            {success && <p className="alert alert-success" role="status">{success}</p>}

            <fieldset disabled={busy}>
                <legend className="visually-hidden">Ticket details</legend>

                <p>
                    <label className="form-label d-block">
                        Title
                        <input
                            className="form-control"
                            value={title}
                            onChange={(event) => setTitle(event.target.value)}
                            maxLength={200}
                            required
                        />
                    </label>
                </p>

                <p>
                    <label className="form-label d-block">
                        Description
                        <textarea
                            className="form-control"
                            value={description}
                            onChange={(event) => setDescription(event.target.value)}
                            maxLength={20000}
                            rows={5}
                            required
                        />
                    </label>
                </p>

                <button type="submit" className="btn btn-light">
                    {busy ? 'Creating…' : 'Create ticket'}
                </button>
            </fieldset>
        </form>
    )
}