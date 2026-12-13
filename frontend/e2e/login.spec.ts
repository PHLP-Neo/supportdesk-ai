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