import { useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { Attachment } from './api'
import UploadAttachments from './UploadAttachments'

type AttachmentsProps = {
    ticketId: number
    canUploadAttachments: boolean
    onSessionExpired: () => void
}

function formatFileSize(bytes: number): string {
    if (bytes < 1024) {
        return `${bytes} B`
    }

    if (bytes < 1024 * 1024) {
        return `${(bytes / 1024).toFixed(1)} KB`
    }

    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

export default function Attachments({
    ticketId,
    canUploadAttachments,
    onSessionExpired,
}: AttachmentsProps) {
    const [attachments, setAttachments] = useState<Attachment[]>([])
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')
    const [refresh, setRefresh] = useState(0)

    useEffect(() => {
        let active = true

        api.listAttachments(ticketId)
            .then((result) => {
                if (active) setAttachments(result)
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
                        : 'Unable to load attachments.',
                )
            })
            .finally(() => {
                if (active) setLoading(false)
            })

        return () => {
            active = false
        }
    }, [ticketId, refresh, onSessionExpired])

    function refreshAttachments() {
        setLoading(true)
        setError('')
        setRefresh((value) => value + 1)
    }

    return (
        <section className="border-top pt-4 mt-4">
            <h4 className="h6 mb-3">Attachments</h4>
            {!canUploadAttachments && (
                <p className="small text-body-secondary">
                    Uploads are disabled in the visitor demo.
                </p>
            )}

            {canUploadAttachments && !error && (!loading || refresh > 0) && (
                <UploadAttachments
                    ticketId={ticketId}
                    attachmentCount={attachments.length}
                    onUploaded={refreshAttachments}
                    onSessionExpired={onSessionExpired}
                />
            )}

            <button
                type="button"
                className="btn btn-outline-light btn-sm mb-3"
                onClick={refreshAttachments}
                disabled={loading}
            >
                Refresh attachments
            </button>

            {loading ? (
                <p role="status">Loading attachments…</p>
            ) : error ? (
                <p className="alert alert-danger" role="alert">
                    {error}
                </p>
            ) : attachments.length === 0 ? (
                <p className="text-body-secondary">
                    No attachments yet.
                </p>
            ) : (
                <ul className="list-unstyled mb-0">
                    {attachments.map((attachment) => (
                        <li
                            key={attachment.id}
                            className="border rounded p-3 mb-2"
                        >
                            <div className="d-flex flex-wrap justify-content-between align-items-center gap-3">
                                <div className="text-break">
                                    <strong>
                                        {attachment.original_filename}
                                    </strong>

                                    <div className="small text-body-secondary">
                                        {formatFileSize(attachment.size_bytes)}
                                        {' · '}
                                        <time dateTime={attachment.created_at}>
                                            {new Date(
                                                attachment.created_at,
                                            ).toLocaleString()}
                                        </time>
                                    </div>
                                </div>

                                <a
                                    className="btn btn-outline-light btn-sm"
                                    href={api.attachmentDownloadUrl(
                                        ticketId,
                                        attachment.id,
                                    )}
                                    download
                                >
                                    Download
                                </a>
                            </div>
                        </li>
                    ))}
                </ul>
            )}
        </section>
    )
}