import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api'

const MAX_FILE_SIZE = 5 * 1024 * 1024
const MAX_ATTACHMENTS = 3

const ALLOWED_TYPES = [
    'image/png',
    'image/jpeg',
    'text/plain',
]

type UploadAttachmentsProps = {
    ticketId: number
    attachmentCount: number
    onUploaded: () => void
    onSessionExpired: () => void
}

export default function UploadAttachments({
    ticketId,
    attachmentCount,
    onUploaded,
    onSessionExpired,
}: UploadAttachmentsProps) {
    const [files, setFiles] = useState<File[]>([])
    const [uploading, setUploading] = useState(false)
    const [error, setError] = useState('')
    const [progress, setProgress] = useState('')
    const [retrying, setRetrying] = useState(false)
    const remaining = Math.max(
        0,
        MAX_ATTACHMENTS - attachmentCount,
    )

    async function handleSubmit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()

        if (uploading || files.length === 0) return

        setError('')
        setProgress('')

        if (files.length > remaining) {
            setError(`You can upload only ${remaining} more file(s).`)
            return
        }

        for (const file of files) {
            if (file.size === 0) {
                setError(`${file.name} is empty.`)
                return
            }

            if (file.size > MAX_FILE_SIZE) {
                setError(`${file.name} exceeds the 5 MB limit.`)
                return
            }

            if (!ALLOWED_TYPES.includes(file.type)) {
                setError(`${file.name} has an unsupported file type.`)
                return
            }
        }

        const form = event.currentTarget
        let uploaded = 0

        setUploading(true)

        try {
            for (const file of files) {
                setProgress(
                    `Uploading ${uploaded + 1} of ${files.length}…`,
                )

                await api.uploadAttachment(ticketId, file)
                uploaded++
            }

            setProgress(`${uploaded} file(s) uploaded successfully.`)
            setFiles([])
            setRetrying(false)
            form.reset()
        } catch (requestError: unknown) {
            if (
                requestError instanceof ApiError
                && requestError.status === 401
            ) {
                onSessionExpired()
                return
            }

            const message = requestError instanceof Error
                ? requestError.message
                : 'Unable to upload attachment.'

            const canRetry =
                requestError instanceof ApiError
                && requestError.status === 503
                && message === 'Attachment storage unavailable'

            if (canRetry) {
                const pendingFiles = files.slice(uploaded)

                setFiles(pendingFiles)
                setRetrying(true)

                setError(
                    `${uploaded} file(s) uploaded. ${message}. `
                    + `${pendingFiles.length} file(s) remaining.`,
                )
            } else {
                setFiles([])
                setRetrying(false)

                setError(
                    `${uploaded} file(s) uploaded. ${message}`,
                )
            }

            form.reset()
            setProgress('')
        } finally {
            setUploading(false)
            onUploaded()
        }
    }
    
    return (
        <form onSubmit={handleSubmit} className="mb-4">
            <p className="small text-body-secondary">
                PNG, JPEG or plain text. Maximum 5 MB per file.
                {' '}
                {attachmentCount} of {MAX_ATTACHMENTS} attachments used.
            </p>

            {error && (
                <p className="alert alert-danger" role="alert">
                    {error}
                </p>
            )}

            {progress && (
                <p className="small" role="status">
                    {progress}
                </p>
            )}

            {remaining > 0 ? (
                <>
                    <label
                        htmlFor="attachment-files"
                        className="form-label"
                    >
                        Select files
                    </label>

                    <input
                        id="attachment-files"
                        type="file"
                        className="form-control mb-3"
                        multiple
                        accept=".png,.jpg,.jpeg,.txt"
                        disabled={uploading}
                        onChange={(event) => {
                            setFiles(
                                Array.from(event.target.files ?? []),
                            )
                            setError('')
                            setProgress('')
                            setRetrying(false)
                        }}
                    />

                    {retrying && (
                        <div className="mb-3">
                            <p className="small mb-1">
                                Pending uploads
                            </p>

                            <ul className="small text-body-secondary">
                                {files.map((file, index) => (
                                    <li
                                        key={`${file.name}-${index}`}
                                        className="text-break"
                                    >
                                        {file.name}
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}

                    <button
                        type="submit"
                        className="btn btn-light"
                        disabled={uploading || files.length === 0}
                    >
                        {uploading
                            ? 'Uploading…'
                            : retrying
                                ? 'Retry remaining files'
                                : 'Upload files'}
                    </button>
                </>
            ) : (
                <p className="text-body-secondary">
                    Attachment limit reached.
                </p>
            )}
        </form>
    )
}