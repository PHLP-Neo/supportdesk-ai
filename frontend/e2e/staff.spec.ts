import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'


async function signIn(page: Page, email: string) {
    await page.goto('/')

    await page.getByLabel('Email').fill(email)
    await page.getByLabel('Password').fill('playwright-test-only')

    await page.getByRole('button', { name: 'Sign in' }).click()

    await expect(
        page.getByRole('heading', { name: 'Tickets', exact: true }),
    ).toBeVisible()
}


async function openTicket(page: Page, title: string) {
    const ticket = page.getByRole('listitem').filter({
        hasText: title,
    })

    await ticket.getByRole('button', {
        name: 'View details',
    }).click()

    await expect(
        page.getByRole('region', { name: 'Ticket details' }),
    ).toContainText(title)
}


test('staff manages a ticket and protects internal notes', async ({
    page,
}) => {
    const title = `E2E staff ticket ${crypto.randomUUID()}`
    const internalNote = 'Private investigation in progress.'
    const publicReply = 'We are investigating your issue.'

    await signIn(page, 'customer1.a@example.com')

    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill('Unable to sign in.')

    await page.getByRole('button', { name: 'Create ticket' }).click()

    await expect(
        page.getByText(/Ticket #\d+ created\./),
    ).toBeVisible()

    await page.getByRole('button', { name: 'Sign out' }).click()

    await expect(
        page.getByRole('heading', { name: 'Sign in' }),
    ).toBeVisible()

    await signIn(page, 'agent.a@example.com')
    await openTicket(page, title)

    const details = page.getByRole('region', { name: 'Ticket details' })
    await details.getByRole('combobox', { name: 'Priority', exact: true }).selectOption('high')
    await details.getByRole('combobox', { name: 'Category', exact: true }).selectOption('bug')
    await details.getByRole('combobox', { name: 'Status', exact: true }).selectOption('in_progress')
    await details.getByRole('combobox', { name: 'Assigned agent', exact: true }).selectOption({
        label: 'agent.a@example.com',
    })

    await page.getByRole('button', { name: 'Save changes' }).click()

    await expect(
        page.getByText('Priority: normal → high'),
    ).toBeVisible()

    await expect(
        page.getByText('Status: open → in progress'),
    ).toBeVisible()

    await page.getByRole('checkbox', {
        name: /Internal note/,
    }).check()

    await page.getByRole('textbox', {
        name: 'Internal note',
    }).fill(internalNote)

    await page.getByRole('button', {
        name: 'Save internal note',
    }).click()

    await expect(
        page.getByText(internalNote, { exact: true }),
    ).toBeVisible()

    await page.getByRole('checkbox', {
        name: /Internal note/,
    }).uncheck()

    await page.getByRole('textbox', {
        name: 'Public reply',
    }).fill(publicReply)

    await page.getByRole('button', { name: 'Post reply' }).click()

    await expect(
        page.getByText(publicReply, { exact: true }),
    ).toBeVisible()

    await page.getByRole('button', { name: 'Sign out' }).click()

    await expect(
        page.getByRole('heading', { name: 'Sign in' }),
    ).toBeVisible()

    await signIn(page, 'customer1.a@example.com')
    await openTicket(page, title)

    await expect(
        page.getByText(publicReply, { exact: true }),
    ).toBeVisible()

    await expect(
        page.getByText(internalNote, { exact: true }),
    ).toHaveCount(0)

    await expect(
        page.getByRole('heading', { name: 'Manage ticket' }),
    ).toHaveCount(0)
})


test('stale ticket updates cannot overwrite newer changes', async ({
    page,
    context,
}) => {
    const title = `E2E conflict ticket ${crypto.randomUUID()}`

    await signIn(page, 'agent.a@example.com')

    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill(
        'Testing concurrent ticket updates.',
    )

    await page.getByRole('button', { name: 'Create ticket' }).click()

    await expect(
        page.getByText(/Ticket #\d+ created\./),
    ).toBeVisible()

    await openTicket(page, title)

    const secondPage = await context.newPage()

    await secondPage.goto('/')
    await openTicket(secondPage, title)

    const firstDetails = page.getByRole('region', { name: 'Ticket details' })
    const secondDetails = secondPage.getByRole('region', { name: 'Ticket details' })

    await expect(
        secondDetails.getByRole('combobox', { name: 'Priority', exact: true })
    ).toHaveValue('normal')

    await firstDetails.getByRole('combobox', { name: 'Priority', exact: true }).selectOption('high')

    await page.getByRole('button', {
        name: 'Save changes',
    }).click()

    await expect(
        page.getByText('Priority: normal → high'),
    ).toBeVisible()

    await secondDetails.getByRole('combobox', { name: 'Category', exact: true }).selectOption('feature')

    await secondPage.getByRole('button', {
        name: 'Save changes',
    }).click()

    await expect(
        secondPage.getByText(/Someone else updated this ticket/),
    ).toBeVisible()

    await expect(
        secondDetails.getByRole('combobox', { name: 'Category', exact: true })
    ).toHaveValue('feature')

    await expect(
        secondPage.getByRole('button', { name: 'Save changes' }),
    ).toBeDisabled()

    await secondPage.getByRole('button', {
        name: 'Close details',
    }).click()

    await openTicket(secondPage, title)

    await expect(
        secondDetails.getByRole('combobox', { name: 'Priority', exact: true })
    ).toHaveValue('high')

    await expect(
        secondDetails.getByRole('combobox', { name: 'Category', exact: true })
    ).toHaveValue('')

    await expect(
        secondPage.getByText('Priority: normal → high'),
    ).toBeVisible()

    await expect(
        secondPage.getByText(/Updated by user #/),
    ).toHaveCount(1)
})


test('staff can review and override a category suggestion before saving', async ({ page }) => {
    const title = `E2E category suggestion ${crypto.randomUUID()}`

    await signIn(page, 'agent.a@example.com')
    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill('Export crashes after the update.')
    await page.getByRole('button', { name: 'Create ticket' }).click()
    await expect(page.getByText(/Ticket #\d+ created\./)).toBeVisible()

    await page.route('**/api/v1/tickets/*/category-suggestion', async (route) => {
        await route.fulfill({
            json: { category: 'bug', model_version: 'test-v1' },
        })
    })

    await openTicket(page, title)
    const category = page.getByLabel('Category', { exact: true })
    const suggest = page.getByRole('button', { name: 'Suggest category' })

    await expect(category).toHaveValue('')
    await suggest.click()
    await expect(category).toHaveValue('bug')
    await expect(page.getByText('Suggested bug · test-v1')).toBeVisible()

    await page.getByRole('button', { name: 'Close details' }).click()
    await openTicket(page, title)
    await expect(category).toHaveValue('')

    await suggest.click()
    await expect(category).toHaveValue('bug')
    await category.selectOption('question')
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByText('Category: Not set → question')).toBeVisible()

    await page.reload()
    await openTicket(page, title)
    await expect(category).toHaveValue('question')
})


test('staff can edit a cited reply draft without posting it', async ({ page }) => {
    const title = `E2E reply draft ${crypto.randomUUID()}`
    const draftText = 'Raise HTTPException with status code 404.'
    const editedText = 'Raise HTTPException when the item does not exist.'
    const sourceUrl = 'https://docs.example.invalid/handling-errors'

    await signIn(page, 'customer1.a@example.com')
    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill('How do I return a 404 in FastAPI?')
    await page.getByRole('button', { name: 'Create ticket' }).click()
    const created = page.getByText(/Ticket #\d+ created\./)
    await expect(created).toBeVisible()
    const ticketId = (await created.innerText()).match(/#(\d+)/)?.[1]
    expect(ticketId).toBeDefined()

    await page.getByRole('button', { name: 'Sign out' }).click()
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
    await signIn(page, 'agent.a@example.com')

    await page.route(`**/api/v1/tickets/${ticketId}/reply-draft`, async (route) => {
        expect(route.request().method()).toBe('POST')
        expect(route.request().postDataJSON()).toEqual({
            query: 'HTTPException',
            product_version: 'fastapi-0124309',
            limit: 3,
        })
        await route.fulfill({
            json: {
                status: 'draft',
                text: draftText,
                citations: [{
                    publication_id: 1,
                    revision_id: 2,
                    chunk_id: 3,
                    title: 'Handling errors',
                    source_url: sourceUrl,
                    ordinal: 0,
                    passage: 'Raise HTTPException to return an HTTP error.',
                    score: 0.1,
                }],
            },
        })
    })

    await openTicket(page, title)
    const emptyConversation = page.getByText('No replies on this page.', { exact: true })
    await expect(emptyConversation).toBeVisible()

    await page.getByLabel('Product version').fill('fastapi-0124309')
    await page.getByLabel('Search phrase').fill('HTTPException')
    await page.getByRole('button', { name: 'Draft reply' }).click()

    const draft = page.getByRole('region', { name: 'Reply draft' })
    const editor = draft.getByRole('textbox', { name: 'Editable reply draft' })
    await expect(editor).toHaveValue(draftText)
    await expect(draft.getByRole('link', { name: 'Handling errors' }))
        .toHaveAttribute('href', sourceUrl)
    await expect(draft.getByText('Raise HTTPException to return an HTTP error.'))
        .toBeVisible()

    await editor.fill(editedText)
    await expect(editor).toHaveValue(editedText)
    await expect(page.getByRole('textbox', { name: 'Public reply' })).toHaveValue('')

    await page.reload()
    await openTicket(page, title)
    await expect(emptyConversation).toBeVisible()
})


test('staff can edit a cited reply draft returned by the job queue', async ({ page }) => {
    const title = `E2E queued draft ${crypto.randomUUID()}`
    const draftText = 'Raise HTTPException with status code 404.'
    const jobId = 1001
    let polls = 0

    await signIn(page, 'agent.a@example.com')
    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill('How do I return a 404 in FastAPI?')
    await page.getByRole('button', { name: 'Create ticket' }).click()
    await openTicket(page, title)

    await page.route('**/api/v1/jobs/drafts/status', (route) =>
        route.fulfill({ json: { enabled: true } }),
    )
    await page.route('**/api/v1/tickets/*/reply-draft/jobs', async (route) => {
        expect(route.request().method()).toBe('POST')
        expect(route.request().postDataJSON()).toEqual({
            query: 'HTTPException',
            product_version: 'fastapi-0124309',
            limit: 3,
        })
        await route.fulfill({ status: 202, json: { id: jobId, state: 'queued' } })
    })
    await page.route(`**/api/v1/jobs/${jobId}`, (route) => {
        polls += 1
        return route.fulfill({
            json: { id: jobId, state: polls === 1 ? 'running' : 'succeeded' },
        })
    })
    await page.route(`**/api/v1/jobs/${jobId}/reply-draft`, (route) =>
        route.fulfill({
            json: {
                status: 'draft',
                text: draftText,
                citations: [{
                    publication_id: 1,
                    revision_id: 2,
                    chunk_id: 3,
                    title: 'Handling errors',
                    source_url: 'https://docs.example.invalid/handling-errors',
                    ordinal: 0,
                    passage: 'Raise HTTPException to return an HTTP error.',
                    score: 0.1,
                }],
            },
        }),
    )

    await page.getByLabel('Search phrase').fill('HTTPException')
    await page.getByRole('button', { name: 'Draft reply' }).click()
    await expect(page.getByRole('button', { name: 'Drafting…' })).toBeDisabled()

    const editor = page.getByRole('textbox', { name: 'Editable reply draft' })
    await expect(editor).toHaveValue(draftText)
    expect(polls).toBe(2)
    await expect(page.getByRole('link', { name: 'Handling errors' })).toBeVisible()
    await editor.fill('Raise HTTPException when the item is missing.')
    await expect(editor).toHaveValue('Raise HTTPException when the item is missing.')
    await expect(page.getByRole('textbox', { name: 'Public reply' })).toHaveValue('')
    await expect(page.getByText('No replies on this page.', { exact: true })).toBeVisible()
})


test('staff can review and override a queued category suggestion before saving', async ({ page }) => {
    const title = `E2E queued category ${crypto.randomUUID()}`
    const jobId = 1002

    await signIn(page, 'agent.a@example.com')
    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill('Export crashes after the update.')
    await page.getByRole('button', { name: 'Create ticket' }).click()
    const created = page.getByText(/Ticket #\d+ created\./)
    await expect(created).toBeVisible()
    const ticketId = (await created.innerText()).match(/#(\d+)/)?.[1]
    expect(ticketId).toBeDefined()

    await page.route('**/api/v1/jobs/classifier/status', (route) =>
        route.fulfill({ json: { enabled: true } }),
    )
    await page.route(`**/api/v1/tickets/${ticketId}/category-suggestion/jobs`, (route) =>
        route.fulfill({ status: 202, json: { id: jobId, state: 'queued' } }),
    )
    await page.route(`**/api/v1/jobs/${jobId}`, (route) =>
        route.fulfill({ json: { id: jobId, state: 'succeeded' } }),
    )
    await page.route(`**/api/v1/jobs/${jobId}/category-suggestion`, (route) =>
        route.fulfill({ json: { category: 'bug', model_version: 'queued-test-v1', job_id: jobId }, }),
    )

    await openTicket(page, title)
    const category = page.getByLabel('Category', { exact: true })
    await page.getByRole('button', { name: 'Suggest category' }).click()
    await expect(category).toHaveValue('bug')
    await expect(page.getByText('Suggested bug · queued-test-v1')).toBeVisible()

    const stored = await page.request.get(`/api/v1/tickets/${ticketId}`)
    expect(stored.ok()).toBeTruthy()
    expect((await stored.json()).category).toBeNull()

    await page.route(`**/api/v1/tickets/${ticketId}`, async (route) => {
        if (route.request().method() !== 'PATCH') {
            await route.continue()
            return
        }

        const update = route.request().postDataJSON()
        expect(update.category).toBe('question')
        expect(update.classification_job_id).toBe(jobId)

        // The mocked job ID only exists in this browser test.
        delete update.classification_job_id
        await route.continue({ postData: JSON.stringify(update) })
    })

    await category.selectOption('question')
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByText('Category: Not set → question')).toBeVisible()

    await page.reload()
    await openTicket(page, title)
    await expect(category).toHaveValue('question')
})


test('admin can stage and publish a searchable document', async ({ page }) => {
    const version = `e2e-publish-${crypto.randomUUID()}`
    const title = `E2E export ticket ${crypto.randomUUID()}`
    await signIn(page, 'admin.a@example.com')

    const admin = page.getByRole('region', { name: 'Knowledge administration' })
    await admin.getByLabel('Product version').fill(version)
    await admin.getByLabel('Source key').fill('export.md')
    await admin.getByLabel('Document title').fill('Export recovery')
    await admin.getByLabel('Source URL').fill('https://docs.example.invalid/export.md')
    await admin.getByLabel('Document text')
        .fill('If a CSV export times out, retry with a smaller date range.')

    const queued = page.waitForResponse((response) =>
        response.url().endsWith('/api/v1/knowledge/import/jobs')
        && response.request().method() === 'POST',
    )
    await admin.getByRole('button', { name: 'Stage document' }).click()
    const response = await queued
    expect(response.status()).toBe(202)
    const { id: jobId } = await response.json()

    // Execute the real task against the test database without starting a broker in CI.
    execFileSync('python', [
        '-c',
        'import sys; from backend.database import engine; '
        + 'assert engine.url.database == "supportdesk_e2e"; '
        + 'from backend.knowledge_jobs import ingest_knowledge_document_job; '
        + 'ingest_knowledge_document_job.run(int(sys.argv[1]))',
        String(jobId),
    ], {
        cwd: fileURLToPath(new URL('../../', import.meta.url)),
        env: {
            ...process.env,
            POSTGRES_DB: 'supportdesk_e2e',
            DOCUMENT_JOBS_ENABLED: 'true',
        },
        timeout: 10_000,
    })

    await expect(admin.getByRole('status')).toContainText(`Import job #${jobId} completed`)
    await page.getByLabel('Title', { exact: true }).fill(title)
    await page.getByLabel('Description', { exact: true }).fill('How can I finish a CSV export?')
    await page.getByRole('button', { name: 'Create ticket' }).click()
    await openTicket(page, title)

    const search = page.getByRole('region', { name: 'Knowledge search' })
    await search.getByLabel('Product version').fill(version)
    await search.getByLabel('Search phrase').fill('smaller date range')
    await search.getByRole('button', { name: 'Search knowledge' }).click()
    await expect(search.getByText('No published passages matched this search.')).toBeVisible()

    await admin.getByRole('button', { name: 'Publish version' }).click()
    await expect(admin.getByRole('status')).toContainText('Published snapshot #')
    await search.getByRole('button', { name: 'Search knowledge' }).click()
    await expect(search.getByRole('link', { name: 'Export recovery' })).toBeVisible()
    page.once('dialog', (dialog) => dialog.accept())
    await admin.getByRole('button', { name: 'Retire source', exact: true }).click()
    await expect(admin.getByRole('status')).toHaveText(`Retired export.md from ${version}.`)

    await search.getByRole('button', { name: 'Search knowledge' }).click()
    await expect(search.getByText('No published passages matched this search.')).toBeVisible()
    await expect(search.getByRole('link', { name: 'Export recovery' })).toHaveCount(0)
})


test('staff filters tickets, resets pagination, and clears filters', async ({ page }) => {
    await signIn(page, 'agent.a@example.com')
    const headers = { Origin: new URL(page.url()).origin }
    const marker = `filter-${crypto.randomUUID()}`

    async function createTicket(title: string, description: string) {
        const response = await page.request.post('/api/v1/tickets', {
            headers,
            data: { title, description },
        })
        expect(response.status()).toBe(201)
        return response.json()
    }

    const directory = await page.request.get('/api/v1/tickets/assignees')
    expect(directory.ok()).toBeTruthy()
    const agents = await directory.json() as { id: number, email: string }[]
    const agent = agents.find(({ email }) => email === 'agent.a@example.com')
    if (!agent) throw new Error('Expected the seeded agent in the assignee directory')

    const target = await createTicket('Filter target ticket', marker)
    const updated = await page.request.patch(`/api/v1/tickets/${target.id}`, {
        headers,
        data: {
            version: target.version,
            status: 'in_progress',
            priority: 'high',
            category: 'bug',
            assigned_to_id: agent.id,
        },
    })
    expect(updated.ok()).toBeTruthy()

    for (let index = 1; index <= 20; index += 1) {
        await createTicket(`Filter pagination decoy ${index}`, 'Unrelated ticket')
    }

    const pages = page.getByRole('navigation', { name: 'Ticket pages' })
    const form = page.getByRole('form', { name: 'Filter tickets' })
    await page.getByRole('button', { name: 'Refresh tickets' }).click()
    await pages.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(pages.getByText('Page 2', { exact: true })).toBeVisible()

    await form.getByLabel('Search tickets').fill(marker)
    await form.getByRole('combobox', { name: 'Status', exact: true }).selectOption('in_progress')
    await form.getByRole('combobox', { name: 'Priority', exact: true }).selectOption('high')
    await form.getByRole('combobox', { name: 'Category', exact: true }).selectOption('bug')
    await form.getByRole('combobox', { name: 'Assignee', exact: true }).selectOption(String(agent.id))
    await form.getByRole('button', { name: 'Apply filters' }).click()

    await expect(pages.getByText('Page 1', { exact: true })).toBeVisible()
    const matchingTicket = page.getByRole('listitem').filter({ hasText: 'Filter target ticket' })
    await expect(matchingTicket).toHaveCount(1)
    await expect(page.getByText('Filter pagination decoy 20')).toHaveCount(0)

    await page.getByRole('button', { name: 'Refresh tickets' }).click()
    await expect(matchingTicket).toBeVisible()
    await expect(page.getByText('Filter pagination decoy 20')).toHaveCount(0)

    await form.getByLabel('Search tickets').fill(`no-match-${marker}`)
    await form.getByRole('button', { name: 'Apply filters' }).click()
    await expect(page.getByText('No tickets match these filters.')).toBeVisible()

    await form.getByRole('button', { name: 'Clear filters' }).click()
    await expect(form.getByLabel('Search tickets')).toHaveValue('')
    await expect(
        form.getByRole('combobox', { name: 'Assignee', exact: true }),
    ).toHaveValue('')
    await expect(pages.getByText('Page 1', { exact: true })).toBeVisible()
    await expect(page.getByText('Filter pagination decoy 20')).toBeVisible()
})


test('admin filters failed jobs and queues a retry', async ({ page }) => {
    const failedJob = {
        id: 72,
        ticket_id: 3,
        kind: 'ticket.resolved',
        state: 'failed',
        attempts: 3,
        manual_retries: 0,
        error_code: 'webhook_http_503',
        created_at: '2026-12-19T08:30:00Z',
    }
    const queuedJob = {
        ...failedJob,
        state: 'queued',
        attempts: 0,
        manual_retries: 1,
        error_code: null,
    }
    let job = failedJob
    let retryCalls = 0

    await page.route((url) => url.pathname === '/api/v1/jobs', (route) => {
        const state = new URL(route.request().url()).searchParams.get('state')
        return route.fulfill({ json: !state || state === job.state ? [job] : [] })
    })
    await page.route('**/api/v1/jobs/72/retry', async (route) => {
        expect(route.request().method()).toBe('POST')
        retryCalls += 1
        job = queuedJob
        await route.fulfill({ status: 202, json: job })
    })

    await signIn(page, 'admin.a@example.com')

    const dashboard = page.getByRole('region', { name: 'Background jobs' })
    const row = dashboard.getByRole('row').filter({
        has: page.getByRole('rowheader', { name: '#72', exact: true }),
    })

    await dashboard.getByLabel('Job status').selectOption('failed')
    await expect(row).toContainText('webhook_http_503')
    await row.getByRole('button', { name: 'Retry', exact: true }).click()

    await expect(dashboard.getByText('Job #72 queued for retry.')).toBeVisible()
    await expect(dashboard.getByText('No jobs match this filter.')).toBeVisible()
    expect(retryCalls).toBe(1)

    await dashboard.getByLabel('Job status').selectOption('queued')
    await expect(row.getByRole('cell', { name: 'queued', exact: true })).toBeVisible()
    await expect(row.getByRole('button', { name: 'Retry', exact: true })).toHaveCount(0)
})


test('admin changes the UTC operations window', async ({ page }) => {
    await page.route('**/api/v1/operations/summary', (route) => route.fulfill({
        json: {
            open_by_status: { open: 2, in_progress: 1 },
            open_by_priority: { low: 1, normal: 0, high: 2, urgent: 0 },
        },
    }))
    await page.route((url) => url.pathname === '/api/v1/operations/durations', (route) => {
        const params = new URL(route.request().url()).searchParams
        const start = params.get('start_date')
        const end = params.get('end_date')
        const fixtureDay = start === '2026-12-19' && end === '2026-12-19'

        return route.fulfill({
            json: {
                start_date: start,
                end_date: end,
                ticket_count: fixtureDay ? 3 : 0,
                first_reply_median_seconds: fixtureDay ? 1200 : null,
                without_first_reply: fixtureDay ? 1 : 0,
                resolution_median_seconds: fixtureDay ? 5400 : null,
                without_resolution: fixtureDay ? 1 : 0,
            },
        })
    })

    await signIn(page, 'admin.a@example.com')
    const dashboard = page.getByRole('region', { name: 'Operations dashboard' })
    const counts = dashboard.getByText('Open: 2 · In progress: 1', { exact: true })
    await expect(counts).toBeVisible()

    await dashboard.getByLabel('Start date (UTC)', { exact: true }).fill('2026-12-19')
    await dashboard.getByLabel('End date (UTC)', { exact: true }).fill('2026-12-19')
    await dashboard.getByRole('button', { name: 'Apply dates' }).click()

    await expect(dashboard.getByText(
        'Tickets created from 2026-12-19 to 2026-12-19 UTC: 3',
    )).toBeVisible()
    await expect(dashboard.getByText('20.0 min · 1 without a reply')).toBeVisible()
    await expect(dashboard.getByText('90.0 min · 1 without a resolution')).toBeVisible()
    await expect(counts).toBeVisible()
})


test('admin invites an agent and sees the accepted account', async ({ page, browser }) => {
    const email = `00-account-${crypto.randomUUID()}@example.com`
    const password = 'invited-e2e-agent-only'

    await signIn(page, 'admin.a@example.com')

    const admin = page.getByRole('region', { name: 'Account administration' })
    await admin.getByLabel('Invitee email', { exact: true }).fill(email)
    await admin.getByRole('combobox', { name: 'Invitation role', exact: true })
        .selectOption('agent')
    await admin.getByRole('button', { name: 'Create invitation', exact: true }).click()

    await expect(admin.getByText(`Invitation created for ${email}.`)).toBeVisible()
    const token = await admin.getByLabel('Invitation token', { exact: true }).inputValue()
    expect(token).not.toBe('')

    const inviteeContext = await browser.newContext()
    try {
        const invitee = await inviteeContext.newPage()
        await invitee.goto(new URL('/', page.url()).href)
        await invitee.getByRole('button', { name: 'Join with an invitation' }).click()
        await invitee.getByLabel('Invitation token', { exact: true }).fill(token)
        await invitee.getByLabel('New password', { exact: true }).fill(password)
        await invitee.getByRole('button', { name: 'Create account', exact: true }).click()

        await expect(invitee.getByText('Account created. Sign in with your new password.')).toBeVisible()
        await invitee.getByLabel('Email', { exact: true }).fill(email)
        await invitee.getByLabel('Password', { exact: true }).fill(password)
        await invitee.getByRole('button', { name: 'Sign in', exact: true }).click()
        await expect(invitee.getByText('Role: agent', { exact: true })).toBeVisible()
        await expect(invitee.getByRole('region', { name: 'Account administration' })).toHaveCount(0)
        await admin.getByRole('button', { name: 'Refresh accounts', exact: true }).click()
        const account = admin.getByRole('row').filter({
            has: page.getByRole('rowheader', { name: email, exact: true }),
        })
        await expect(account.getByRole('cell', { name: 'agent', exact: true })).toBeVisible()

        await account.getByRole('button', { name: 'Change to customer', exact: true }).click()
        await expect(account.getByRole('cell', { name: 'customer', exact: true })).toBeVisible()
        await expect(admin.getByText(
            `${email} is now customer. They need to sign in again.`,
        )).toBeVisible()

        await invitee.reload()
        await expect(invitee.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible()
        await invitee.getByLabel('Email', { exact: true }).fill(email)
        await invitee.getByLabel('Password', { exact: true }).fill(password)
        await invitee.getByRole('button', { name: 'Sign in', exact: true }).click()
        await expect(invitee.getByText('Role: customer', { exact: true })).toBeVisible()
    } finally {
        await inviteeContext.close()
    }
})


test('admin saves and disables an approved resolution webhook', async ({ page }) => {
    await signIn(page, 'admin.a@example.com')

    const panel = page.getByRole('region', { name: 'Resolution webhook' })
    const destination = panel.getByRole('combobox', { name: 'Webhook destination' })
    const save = panel.getByRole('button', { name: 'Save webhook settings' })

    await expect(destination).toHaveValue('')
    await destination.selectOption('resolution-webhook')
    await save.click()
    await expect(panel.getByText('Resolution webhook enabled.')).toBeVisible()

    await page.reload()
    await expect(destination).toHaveValue('resolution-webhook')

    await destination.selectOption('')
    await save.click()
    await expect(panel.getByText('Resolution webhook disabled.')).toBeVisible()

    await page.reload()
    await expect(destination).toHaveValue('')
})
