export type User = {
    id: number
    organisation_id: number
    email: string
    role: 'customer' | 'agent' | 'admin'
}

export type Ticket = {
    id: number
    organisation_id: number
    created_by_id: number
    assigned_to_id: number | null
    title: string
    description: string
    category: string | null
    priority: string
    status: string
    version: number
    created_at: string
    updated_at: string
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

export class ApiError extends Error {
    status: number

    constructor(status: number, message: string) {
        super(message)
        this.name = 'ApiError'
        this.status = status
    }
}

async function request<T>(
    path: string,
    method = 'GET',
    body?: unknown,
): Promise<T> {
    const response = await fetch(`/api/v1${path}`, {
        method,
        credentials: 'same-origin',
        headers: body === undefined
            ? undefined
            : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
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

export const api = {
    me: () => request<User>('/auth/me'),

    login: (email: string, password: string) =>
        request<User>('/auth/login', 'POST', { email, password }),

    logout: () => request<void>('/auth/logout', 'POST'),

    listTickets: (offset = 0, limit = 20) =>
        request<Ticket[]>(`/tickets?offset=${offset}&limit=${limit}`),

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
  }