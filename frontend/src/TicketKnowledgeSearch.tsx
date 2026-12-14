import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api'
import type { KnowledgeHit } from './api'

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

    async function handleSearch(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        if (searching || !query.trim() || !productVersion.trim()) return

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

    return (
        <section className="border-top pt-4 mt-4" aria-label="Knowledge search">
            <h4 className="h6 mb-3">Knowledge search</h4>
            <form onSubmit={handleSearch}>
                <fieldset disabled={searching}>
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
                </fieldset>
            </form>

            {error && <p className="alert alert-danger mt-3" role="alert">{error}</p>}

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