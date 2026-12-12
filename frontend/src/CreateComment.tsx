import { useState } from 'react'
import { api, ApiError } from './api'

type CreateCommentProps = {
    ticketId: number
    isStaff: boolean
    onCreated: () => void
    onSessionExpired: () => void
}

export default function CreateComment({
    ticketId,
    isStaff,
    onCreated,
    onSessionExpired,
}: CreateCommentProps) {
    const [body, setBody] = useState('')
    const [isInternal, setIsInternal] = useState(false)
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState('')
    const [success, setSuccess] = useState('')

    const postingInternal = isStaff && isInternal

    async function handleSubmit() {
        if (busy) return

        setError('')
        setSuccess('')

        if (!body.trim()) {
            setError('Enter a message.')
            return
        }

        setBusy(true)

        try {
            await api.createComment(ticketId, {
                body: body.trim(),
                is_internal: postingInternal,
            })

            setBody('')
            setSuccess(
                postingInternal ? 'Internal note saved.' : 'Public reply posted.',
            )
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
                    : 'Unable to save your message.',
            )
        } finally {
            setBusy(false)
        }
    }

    return (
        <form
            className="mb-4"
            onSubmit={(event) => {
                event.preventDefault()
                void handleSubmit()
            }}
        >
            {error && (
                <p className="alert alert-danger" role="alert">{error}</p>
            )}

            {success && (
                <p className="alert alert-success" role="status">{success}</p>
            )}

            <fieldset disabled={busy}>
                <legend className="visually-hidden">Write a message</legend>

                {isStaff && (
                    <div className="form-check mb-3">
                        <label className="form-check-label">
                            <input
                                type="checkbox"
                                className="form-check-input"
                                checked={isInternal}
                                onChange={(event) => setIsInternal(event.target.checked)}
                            />
                            Internal note — visible only to staff
                        </label>
                    </div>
                )}

                <label className="form-label d-block">
                    {postingInternal ? 'Internal note' : 'Public reply'}
                    <textarea
                        className="form-control"
                        value={body}
                        onChange={(event) => setBody(event.target.value)}
                        maxLength={20000}
                        rows={4}
                        required
                    />
                </label>

                <button type="submit" className="btn btn-light mt-2">
                    {busy
                        ? 'Saving…'
                        : postingInternal
                            ? 'Save internal note'
                            : 'Post reply'}
                </button>
            </fieldset>
        </form>
    )
}