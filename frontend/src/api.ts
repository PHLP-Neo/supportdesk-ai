export type User = {
    id: number
    organisation_id: number
    email: string
    role: 'customer' | 'agent' | 'admin'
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
  }