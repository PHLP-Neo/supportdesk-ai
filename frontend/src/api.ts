export type User = {
    id: number
    organisation_id: number
    email: string
    role: 'customer' | 'agent' | 'admin'
    is_demo: boolean
}

export type TicketPriority = 'low' | 'normal' | 'high' | 'urgent'

export type CategorySuggestion = {
    category: TicketCategory
    model_version: string
    job_id?: number
}

export type KnowledgeHit = {
    publication_id: number
    revision_id: number
    chunk_id: number
    title: string
    source_url: string
    ordinal: number
    passage: string
    score: number
}

export type ReplyDraft = {
    status: 'draft' | 'insufficient_evidence'
    text: string | null
    citations: KnowledgeHit[]
}

export type TicketCategory =
    | 'bug'
    | 'feature'
    | 'question'
    | 'documentation'

export type TicketStatus = 'open' | 'in_progress' | 'resolved'

export type TicketFilters = {
    q?: string
    status?: TicketStatus
    priority?: TicketPriority
    category?: TicketCategory
    assigned_to_id?: number
}

export type Ticket = {
    id: number
    organisation_id: number
    created_by_id: number
    assigned_to_id: number | null
    title: string
    description: string
    category: TicketCategory | null
    priority: TicketPriority
    status: TicketStatus
    version: number
    created_at: string
    updated_at: string
}

export type Attachment = {
    id: number
    ticket_id: number
    uploaded_by_id: number
    original_filename: string
    content_type: string
    size_bytes: number
    sha256: string
    created_at: string
}

export type TicketCreate = {
    title: string
    description: string
  }

export type TicketComment = {
    id: number
    organisation_id: number
    ticket_id: number
    author_id: number
    body: string
    is_internal: boolean
    created_at: string
}

export type CommentCreate = {
    body: string
    is_internal: boolean
}

export type TicketUpdate = {
    version: number
    assigned_to_id?: number | null
    priority?: TicketPriority
    category?: TicketCategory | null
    status?: TicketStatus
    classification_job_id?: number
}

export type TicketAssignee = {
    id: number
    email: string
}

export type TicketAuditEvent = {
    id: number
    organisation_id: number
    ticket_id: number
    actor_id: number
    version_before: number
    version_after: number
    changes: Record<string, {
        before: string | number | null
        after: string | number | null
    }>
    created_at: string
}

export class ApiError extends Error {
    status: number

    constructor(status: number, message: string) {
        super(message)
        this.name = 'ApiError'
        this.status = status
    }
}

type JobStatus = {
    id: number
    state: 'queued' | 'running' | 'succeeded' | 'failed'
}

export type AdminJob = JobStatus & {
    ticket_id: number | null
    kind: string
    attempts: number
    manual_retries: number
    error_code: string | null
    created_at: string
}

export type OperationsSummary = {
    open_by_status: Record<'open' | 'in_progress', number>
    open_by_priority: Record<TicketPriority, number>
}

export type OperationsDurations = {
    start_date: string
    end_date: string
    ticket_count: number
    first_reply_median_seconds: number | null
    without_first_reply: number
    resolution_median_seconds: number | null
    without_resolution: number
}

export type OrganisationAccount = Pick<User, 'id' | 'email' | 'role'>

export type InvitationRole = 'customer' | 'agent'

export type CreatedInvitation = {
    email: string
    role: InvitationRole
    token: string
    expires_at: string
}

export type ResolutionWebhookSettings = {
    destination: string | null
    approved_destinations: { id: string; label: string }[]
}

async function request<T>(
    path: string,
    method = 'GET',
    body?: unknown,
    signal?: AbortSignal,
): Promise<T> {

    const isFormData = body instanceof FormData

    const response = await fetch(`/api/v1${path}`, {
        method,
        signal,
        credentials: 'same-origin',
        headers: body === undefined || isFormData
            ? undefined
            : { 'Content-Type': 'application/json' },
        body: body === undefined
            ? undefined
            : isFormData
                ? body
                : JSON.stringify(body),
    })

    if (!response.ok) {
        const error = await response.json().catch(() => null)

        const message = typeof error?.detail === 'string'
            ? error.detail
            : `Request failed (${response.status})`

        throw new ApiError(response.status, message)
    }

    if (response.status === 204) {
        return undefined as T
    }

    return response.json()
}

async function waitForJob(job: JobStatus, signal: AbortSignal): Promise<void> {
    const jobPath = `/jobs/${job.id}`
    for (
        let poll = 0;
        poll < 120 && (job.state === 'queued' || job.state === 'running');
        poll += 1
    ) {
        await new Promise<void>((resolve) => window.setTimeout(resolve, 1000))
        signal.throwIfAborted()
        job = await request<JobStatus>(jobPath, 'GET', undefined, signal)
    }

    if (job.state === 'succeeded') return
    if (job.state === 'failed') {
        throw new Error(`Job #${job.id} failed. Ask an administrator to check it.`)
    }
    throw new Error(`Job #${job.id} is still ${job.state}.`)
}

type KnowledgeImportRequest = {
    product_version: string
    source_key: string
    title: string
    source_url: string
    content: string
}

export const api = {
    me: () => request<User>('/auth/me'),

    listAccounts(limit: number, offset: number, signal: AbortSignal) {
        const params = new URLSearchParams({
            limit: String(limit),
            offset: String(offset),
        })
        return request<OrganisationAccount[]>(`/accounts?${params}`, 'GET', undefined, signal)
    },

    createInvitation: (email: string, role: InvitationRole, signal: AbortSignal) =>
        request<CreatedInvitation>('/auth/invitations', 'POST', { email, role }, signal),

    changeAccountRole: (accountId: number, role: InvitationRole, signal: AbortSignal) =>
        request<OrganisationAccount>(
            `/accounts/${accountId}/role`, 'PATCH', { role }, signal,
        ),

    resolutionWebhookSettings: (signal: AbortSignal) =>
        request<ResolutionWebhookSettings>(
            '/integrations/resolution-webhook', 'GET', undefined, signal,
        ),

    updateResolutionWebhook: (destination: string | null, signal: AbortSignal) =>
        request<ResolutionWebhookSettings>(
            '/integrations/resolution-webhook', 'PUT', { destination }, signal,
            ),

    operationsSummary: (signal: AbortSignal) =>
        request<OperationsSummary>('/operations/summary', 'GET', undefined, signal),

    operationsDurations(startDate: string, endDate: string, signal: AbortSignal) {
        const params = new URLSearchParams({ start_date: startDate, end_date: endDate })
        return request<OperationsDurations>(
            `/operations/durations?${params}`, 'GET', undefined, signal,
        )
    },

    listJobs(
        state: AdminJob['state'] | '',
        limit: number,
        offset: number,
        signal?: AbortSignal,
    ) {
        const params = new URLSearchParams({
            limit: String(limit),
            offset: String(offset),
        })
        if (state) {
            params.set('state', state)
        }
        return request<AdminJob[]>(`/jobs?${params}`, 'GET', undefined, signal)
    },

    retryJob: (jobId: number, signal?: AbortSignal) =>
        request<AdminJob>(`/jobs/${jobId}/retry`, 'POST', undefined, signal),

    knowledgeJobsStatus: (signal: AbortSignal) =>
        request<{ enabled: boolean }>('/knowledge/status', 'GET', undefined, signal),

    async importKnowledgeDocument(body: KnowledgeImportRequest, signal: AbortSignal) {
        const job = await request<JobStatus>('/knowledge/import/jobs', 'POST', body, signal)
        await waitForJob(job, signal)
        return job.id
    },

    publishKnowledge: (productVersion: string, signal: AbortSignal) =>
        request<{ publication_id: number; product_version: string }>(
            '/knowledge/publications', 'POST',
            { product_version: productVersion }, signal,
        ),

    retireKnowledgeSource: (productVersion: string, sourceKey: string, signal: AbortSignal) =>
        request<void>(
            '/knowledge/documents/retire', 'POST',
            { product_version: productVersion, source_key: sourceKey }, signal,
            ),

    demoStatus: () => request<{ enabled: boolean }>('/demo/status'),

    startDemo: () => request<User>('/demo/start', 'POST'),

    switchDemoRole: (role: 'customer' | 'agent') =>
        request<User>(`/demo/role/${role}`, 'POST'),

    registrationStatus: () =>
        request<{ enabled: boolean }>('/auth/registration-status'),

    requestRegistration: (organisationName: string, email: string) =>
        request<{ status: string }>('/auth/register/request', 'POST', {
            organisation_name: organisationName,
            email,
        }),

    activateRegistration: (token: string, password: string) =>
        request<User>('/auth/register/activate', 'POST', { token, password }),

    acceptInvitation: (token: string, password: string) =>
        request<User>('/auth/invitations/accept', 'POST', { token, password }),

    login: (email: string, password: string) =>
        request<User>('/auth/login', 'POST', { email, password }),

    logout: () => request<void>('/auth/logout', 'POST'),

    listTickets: (offset = 0, limit = 20, filters: TicketFilters = {}) => {
        const params = new URLSearchParams({
            offset: String(offset),
            limit: String(limit),
        })
        for (const [key, value] of Object.entries(filters)) {
            if (value !== undefined && value !== '') {
                params.set(key, String(value))
            }
        }
        return request<Ticket[]>(`/tickets?${params}`)
    },

    listOrganisationTicketAssignees: (offset = 0, limit = 20) =>
        request<TicketAssignee[]>(
            `/tickets/assignees?offset=${offset}&limit=${limit}`,
        ),

    getTicket: (ticketId: number) =>
        request<Ticket>(`/tickets/${ticketId}`),

    createTicket: (ticket: TicketCreate) =>
        request<Ticket>('/tickets', 'POST', ticket),

    listComments: (ticketId: number, offset = 0, limit = 20) =>
        request<TicketComment[]>(
            `/tickets/${ticketId}/comments?offset=${offset}&limit=${limit}`,
        ),

    createComment: (ticketId: number, comment: CommentCreate) =>
        request<TicketComment>(
            `/tickets/${ticketId}/comments`,
            'POST',
            comment,
        ),

    async suggestTicketCategory(
        ticketId: number, signal: AbortSignal,
    ): Promise<CategorySuggestion> {
        const { enabled } = await request<{ enabled: boolean }>(
            '/jobs/classifier/status', 'GET', undefined, signal,
        )
        const path = `/tickets/${ticketId}/category-suggestion`
        if (!enabled) {
            return request<CategorySuggestion>(path, 'POST', undefined, signal)
        }

        const job = await request<JobStatus>(`${path}/jobs`, 'POST', undefined, signal)
        await waitForJob(job, signal)
        return request<CategorySuggestion>(
            `/jobs/${job.id}/category-suggestion`, 'GET', undefined, signal,
        )
        },

    searchTicketKnowledge: (ticketId: number, query: string, productVersion: string) =>
        request<KnowledgeHit[]>(`/tickets/${ticketId}/knowledge-search`, 'POST', {
            query,
            product_version: productVersion,
            limit: 3,
                }),

    async draftTicketReply(
        ticketId: number, query: string, productVersion: string, signal: AbortSignal,
    ): Promise<ReplyDraft> {
        const body = { query, product_version: productVersion, limit: 3 }
        const { enabled } = await request<{ enabled: boolean }>(
            '/jobs/drafts/status', 'GET', undefined, signal,
        )
        if (!enabled) {
            return request<ReplyDraft>(
                `/tickets/${ticketId}/reply-draft`, 'POST', body, signal,
            )
        }

        const job = await request<JobStatus>(
            `/tickets/${ticketId}/reply-draft/jobs`, 'POST', body, signal,
        )
        await waitForJob(job, signal)
        return request<ReplyDraft>(
            `/jobs/${job.id}/reply-draft`, 'GET', undefined, signal,
        )
    },

    updateTicket: (ticketId: number, update: TicketUpdate) =>
        request<Ticket>(
            `/tickets/${ticketId}`,
            'PATCH',
            update,
        ),

    listTicketAssignees: (
        ticketId: number,
        offset = 0,
        limit = 20,
    ) =>
        request<TicketAssignee[]>(
            `/tickets/${ticketId}/assignees?offset=${offset}&limit=${limit}`,
        ),

    listTicketHistory: (
        ticketId: number,
        offset = 0,
        limit = 20,
    ) =>
        request<TicketAuditEvent[]>(
            `/tickets/${ticketId}/history?offset=${offset}&limit=${limit}`,
            ),

    listAttachments: (ticketId: number) =>
        request<Attachment[]>(
            `/tickets/${ticketId}/attachments`,
        ),

    uploadAttachment: (ticketId: number, file: File) => {
        const formData = new FormData()
        formData.append('file', file)

        return request<Attachment>(
            `/tickets/${ticketId}/attachments`,
            'POST',
            formData,
        )
    },

    attachmentDownloadUrl: (
        ticketId: number,
        attachmentId: number,
    ) =>
        `/api/v1/tickets/${ticketId}/attachments/${attachmentId}/download`,
}
