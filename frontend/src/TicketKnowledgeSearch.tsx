import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api'
import type { KnowledgeHit, ReplyDraft } from './api'

type Props = {
    ticketId: number
    onSessionExpired: () => void
}

export default function TicketKnowledgeSearch({ ticketId, onSessionExpired }: Props) {
    const [query, setQuery] = useState('')
    const [productVersion, setProductVersion] = useState('fastapi-0124309')
    const [hits, setHits] = useState<KnowledgeHit[] | null>(null)
    const [searching, setSearching] = useState(false)
    const [error, setError] = useState('')
    const [generating, setGenerating] = useState(false)
    const [draft, setDraft] = useState<ReplyDraft | null>(null)
    const [draftText, setDraftText] = useState('')
    const draftRequest = useRef<AbortController | null>(null)

    useEffect(() => () => {
        draftRequest.current?.abort()
    }, [])

    async function handleSearch(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        if (generating || searching || !query.trim() || !productVersion.trim()) return

        setSearching(true)
        setError('')
        setHits(null)

        try {
            setHits(await api.searchTicketKnowledge(
                ticketId, query.trim(), productVersion.trim(),
            ))
        } catch (requestError: unknown) {
            if (requestError instanceof ApiError && requestError.status === 401) {
                onSessionExpired()
                return
            }

            setError(requestError instanceof Error
                ? requestError.message
                : 'Unable to search the knowledge base.')
        } finally {
            setSearching(false)
        }
    }

    async function handleDraft() {
        if (searching || generating || !query.trim() || !productVersion.trim() || draftRequest.current) return

        const controller = new AbortController()
        draftRequest.current = controller

        setGenerating(true)
        setError('')

        try {
            const result = await api.draftTicketReply(
                ticketId, query.trim(), productVersion.trim(), controller.signal,
            )
            if (controller.signal.aborted) return
            setDraft(result)
            setDraftText(result.text ?? '')
        } catch (requestError: unknown) {
            if (controller.signal.aborted) return
            if (requestError instanceof ApiError && requestError.status === 401) {
                onSessionExpired()
                return
            }

            setError(requestError instanceof Error
                ? requestError.message
                : 'Unable to draft a reply.')
        } finally {
            draftRequest.current = null
            if (!controller.signal.aborted) setGenerating(false)
        }
    }

    return (
        <section className="border-top pt-4 mt-4" aria-label="Knowledge search">
            <h4 className="h6 mb-3">Knowledge search</h4>
            <form onSubmit={handleSearch}>
                <fieldset disabled={searching || generating}>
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
                        Search phrase
                        <input
                            className="form-control"
                            value={query}
                            onChange={(event) => setQuery(event.target.value)}
                            maxLength={300}
                            required
                        />
                    </label>
                    <button className="btn btn-outline-light btn-sm" type="submit">
                        {searching ? 'Searching…' : 'Search knowledge'}
                    </button>
                    <button
                        className="btn btn-outline-light btn-sm ms-2"
                        type="button"
                        disabled={!query.trim() || !productVersion.trim()}
                        onClick={handleDraft}
                    >
                        {generating ? 'Drafting…' : 'Draft reply'}
                    </button>
                </fieldset>
            </form>

            {error && <p className="alert alert-danger mt-3" role="alert">{error}</p>}

            {draft?.status === 'insufficient_evidence' && (
                <p className="text-body-secondary mt-3" role="status">
                    There isn’t enough published evidence to draft a reply.
                </p>
            )}

            {draft?.status === 'draft' && (
                <section className="mt-4" aria-label="Reply draft">
                    <label className="form-label d-block">
                        Editable reply draft
                        <textarea
                            className="form-control"
                            rows={5}
                            maxLength={4000}
                            value={draftText}
                            onChange={(event) => setDraftText(event.target.value)}
                        />
                    </label>
                    <p className="small text-body-secondary">
                        Review the cited passages, then copy your edited text
                        into Public reply when you’re ready to post.
                    </p>

                    <h5 className="h6">Cited passages</h5>
                    <ol className="ps-3">
                        {draft.citations.map((hit) => (
                            <li className="mb-3" key={hit.chunk_id}>
                                {/^https?:\/\//i.test(hit.source_url) ? (
                                    <a href={hit.source_url} target="_blank" rel="noreferrer">
                                        {hit.title}
                                    </a>
                                ) : (
                                    <strong>{hit.title}</strong>
                                )}
                                <p className="mt-1 mb-0">{hit.passage}</p>
                            </li>
                        ))}
                    </ol>
                </section>
            )}

            {hits?.length === 0 && (
                <p className="text-body-secondary mt-3" role="status">
                    No published passages matched this search.
                </p>
            )}

            {hits && hits.length > 0 && (
                <ol className="mt-3 ps-3">
                    {hits.map((hit) => (
                        <li className="mb-3" key={hit.chunk_id}>
                            {/^https?:\/\//i.test(hit.source_url) ? (
                                <a href={hit.source_url} target="_blank" rel="noreferrer">
                                    {hit.title}
                                </a>
                            ) : (
                                <strong>{hit.title}</strong>
                            )}
                            <span className="small text-body-secondary">
                                {' · '}Revision {hit.revision_id} · Passage {hit.ordinal + 1}
                            </span>
                            <p className="mt-1 mb-0">{hit.passage}</p>
                        </li>
                    ))}
                </ol>
            )}
        </section>
    )
}