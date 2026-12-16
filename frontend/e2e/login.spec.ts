import { test, expect } from '@playwright/test'

test('unauthenticated visitor sees the login form', async ({ page }) => {
    await page.goto('/')

    await expect(
        page.getByRole('heading', { name: 'Sign in' }),
    ).toBeVisible()

    await expect(page.getByLabel('Email')).toBeVisible()

    await expect(page.getByLabel('Password')).toBeVisible()

    await expect(
        page.getByRole('button', { name: 'Sign in' }),
    ).toBeVisible()

    await expect(
        page.getByRole('button', { name: 'Sign out' }),
    ).toHaveCount(0)
})

test('shows an error when an activation link is reused', async ({ page }) => {
    const token = 'a'.repeat(43)
    const password = 'playwright-test-only'
    const errorMessage = 'Invalid or expired activation link'

    await page.route('**/api/v1/auth/register/activate', async (route) => {
        expect(route.request().method()).toBe('POST')
        expect(route.request().postDataJSON()).toEqual({ token, password })
        await route.fulfill({ status: 400, json: { detail: errorMessage } })
    })

    await page.goto(`/#activate=${token}`)
    const form = page.getByRole('region', { name: 'Account setup' })
    await expect(form.getByRole('heading', { name: 'Choose a password' })).toBeVisible()
    await expect(page).toHaveURL('http://127.0.0.1:5174/')

    await form.getByLabel('New password').fill(password)
    await form.getByRole('button', { name: 'Create account' }).click()

    await expect(form.getByRole('alert')).toHaveText(errorMessage)
})
