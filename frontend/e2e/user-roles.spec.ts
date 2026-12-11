import { expect, test, type Page } from '@playwright/test';

// The app runs with AUTH_PROVIDER=static, so the real /api/me answers as the admin. A user is simulated by
// answering /api/me in the browser (page.route), which is what the per-user storage keys depend on.

const USER_A = { id: 'user-a', email: 'a@test.io', role: 'user' };
const USER_B = { id: 'user-b', email: 'b@test.io', role: 'user' };

async function actAs(page: Page, user: typeof USER_A | null) {
  await page.unroute('/api/me').catch(() => undefined);
  if (user) await page.route('/api/me', (route) => route.fulfill({ json: user }));
}

async function openSystemSettings(page: Page) {
  // As drawn, the panel has no System row: it is the last part of Settings.
  await page.getByRole('button', { name: 'Settings', exact: true }).click();
  await page
    .getByRole('navigation', { name: 'Settings sections' })
    .getByRole('button', { name: 'System', exact: true })
    .click();
  await expect(page.getByRole('region', { name: 'Settings' })).toBeVisible();
}
const parts = (page: Page) => page.getByRole('navigation', { name: 'Settings sections' });

test('admin sees the signed-in email and the admin controls', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('link', { name: 'Logs' })).toBeVisible();
  await openSystemSettings(page);
  // Who is signed in is part of Settings, System.
  await expect(page.getByText(/Signed in as/)).toBeVisible();
  await expect(page.getByText('Code runner', { exact: true })).toBeVisible();
  await expect(parts(page).getByRole('button', { name: 'Models' })).toBeVisible();
  await expect(parts(page).getByRole('button', { name: 'Providers' })).toBeVisible();
  await expect(parts(page).getByRole('button', { name: 'Agents' })).toBeVisible();
});

test('a user sees no admin controls', async ({ page }) => {
  await actAs(page, USER_A);
  await page.goto('/');
  await expect(page.getByRole('link', { name: 'Logs' })).toHaveCount(0);
  await openSystemSettings(page);
  await expect(page.getByText(`Signed in as ${USER_A.email}`, { exact: false })).toBeVisible();
  await expect(page.getByText('Code runner', { exact: true })).toHaveCount(0);
  await expect(parts(page).getByRole('button', { name: 'Models' })).toHaveCount(0);
  await expect(parts(page).getByRole('button', { name: 'Providers' })).toHaveCount(0);
  await expect(parts(page).getByRole('button', { name: 'Agents' })).toHaveCount(0);
  await expect(parts(page).getByRole('button', { name: 'Skills' })).toBeVisible();
  await page.goto('/logs');
  await expect(page.getByText('Not available')).toBeVisible();
});

test("one user's chat settings do not reach another user or the admin", async ({ page }) => {
  // user A turns Vision input on
  await actAs(page, USER_A);
  await page.goto('/');
  await openSystemSettings(page);
  await page.getByRole('switch', { name: /Vision input/ }).check();
  expect(await page.evaluate(() => localStorage.getItem('my_ai_vision_enabled:user-a'))).toBe(
    'true',
  );

  // user B starts from the defaults
  await actAs(page, USER_B);
  await page.goto('/');
  await openSystemSettings(page);
  await expect(page.getByRole('switch', { name: /Vision input/ })).not.toBeChecked();
  expect(await page.evaluate(() => localStorage.getItem('my_ai_vision_enabled:user-b'))).toBeNull();

  // the admin (the real /api/me) keeps the original key names and is untouched by A's choice
  await actAs(page, null);
  await page.goto('/');
  await openSystemSettings(page);
  await expect(page.getByRole('switch', { name: /Vision input/ })).not.toBeChecked();
  expect(await page.evaluate(() => localStorage.getItem('my_ai_vision_enabled'))).toBeNull();
});
