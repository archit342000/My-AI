import { expect, test, type Page } from '@playwright/test';
import { must } from '../src/test/must';

// The device endpoints and the two chats are answered in the browser, so the spec needs only the
// frontend (the real /api/me answers as the admin under the static auth provider). The answers keep
// state: the list returns the seeded devices, and a sign-out marks the device revoked.

interface Device {
  id: string;
  name: string;
  created_at: number;
  last_seen_at: number | null;
  revoked_at: number | null;
}

async function mockDevices(page: Page, seeded: Device[] = []) {
  const devices: Device[] = seeded;
  await page.route(/\/api\/devices(\/.*)?$/, (route) => {
    const request = route.request();
    const id = decodeURIComponent(new URL(request.url()).pathname.split('/')[3] ?? '');
    if (request.method() === 'DELETE') {
      const device = devices.find((d) => d.id === id);
      if (!device) return route.fulfill({ status: 404, json: { error: 'Device not found' } });
      device.revoked_at = Date.now();
      return route.fulfill({ json: { success: true } });
    }
    return route.fulfill({ json: devices });
  });
  return devices;
}

async function openDevices(page: Page) {
  await page.goto('/?settings=devices');
  const settings = page.getByRole('region', { name: 'Settings' });
  await expect(settings).toBeVisible();
  return settings;
}

test('signed-in devices: the list shows each phone, there is no add action, and sign out asks first', async ({
  page,
}) => {
  await mockDevices(page, [
    {
      id: '0193a1b2-c3db-7000-8111-22223333444b',
      name: 'Pixel 9',
      created_at: Date.now(),
      last_seen_at: null,
      revoked_at: null,
    },
  ]);
  const settings = await openDevices(page);
  await expect(settings.getByRole('heading', { name: 'Signed-in devices' })).toBeVisible();
  await expect(settings.getByText('Pixel 9')).toBeVisible();
  await expect(settings.getByText('Never used')).toBeVisible();
  await expect(settings.getByRole('button', { name: /add/i })).toHaveCount(0);
  await expect(page.locator('svg[role="img"], .qr')).toHaveCount(0);

  await settings.getByRole('button', { name: 'Sign out Pixel 9' }).click();
  const confirm = page.getByRole('dialog', { name: 'Sign out this device?' });
  await expect(confirm).toContainText('Pixel 9');
  await confirm.getByRole('button', { name: 'Sign out' }).click();
  await expect(settings.getByText('Signed out', { exact: true })).toBeVisible();
  await expect(settings.getByRole('button', { name: 'Sign out Pixel 9' })).toHaveCount(0);
});

test('with no devices the section says so and offers no action', async ({ page }) => {
  await mockDevices(page);
  const settings = await openDevices(page);
  await expect(settings.getByText('No signed-in devices')).toBeVisible();
  await expect(settings.locator('.dev').getByRole('button')).toHaveCount(0);
});

test('a forked chat shows a link to its original in the header, and following it opens the original', async ({
  page,
}) => {
  const chat = (id: string, title: string, over: Record<string, unknown> = {}) => ({
    id,
    title,
    is_running: false,
    messages: [
      { id: 1, chat_id: id, role: 'user', content: `question in ${title}`, parent_type: 'main' },
    ],
    ...over,
  });
  await page.route(/\/api\/chats\/orig-1$/, (route) =>
    route.fulfill({ json: chat('orig-1', 'The original') }),
  );
  await page.route(/\/api\/chats\/fork-1$/, (route) =>
    route.fulfill({
      json: chat('fork-1', 'The fork', { forked_from: 'uuid-orig', forked_from_id: 'orig-1' }),
    }),
  );
  await page.goto('/chat/fork-1');
  await expect(page.getByText('question in The fork')).toBeVisible();
  await page.getByRole('link', { name: 'Forked from the original chat' }).click();
  await expect(page).toHaveURL(/\/chat\/orig-1$/);
  await expect(page.getByText('question in The original')).toBeVisible();
  await expect(page.getByText(/Forked from/)).toHaveCount(0);
});

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('the signed-in devices list fits the screen with the longest name and Sign out is reachable', async ({
    page,
  }) => {
    await mockDevices(page, [
      {
        id: '0193a1b2-c3db-7000-8111-22223333444b',
        name: 'N'.repeat(80),
        created_at: Date.now(),
        last_seen_at: null,
        revoked_at: null,
      },
    ]);
    const settings = await openDevices(page);
    const signOut = settings.getByRole('button', { name: /^Sign out N/ });
    await expect(signOut).toBeVisible();
    const box = must(await signOut.boundingBox(), 'button box');
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(390);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBe(0);
  });
});
