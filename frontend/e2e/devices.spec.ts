import { expect, test, type Page } from '@playwright/test';
import { must } from '../src/test/must';

// The device endpoints and the two chats are answered in the browser, so the spec needs only the
// frontend (the real /api/me answers as the admin under the static auth provider). The answers keep
// state: the list returns what the pairing created, and a revoke marks the device revoked.

interface Device {
  id: string;
  name: string;
  created_at: number;
  last_seen_at: number | null;
  revoked_at: number | null;
}

/** A pairing answer as the server builds it: the payload plus the link the QR code encodes. */
function pairing(name: string, baseUrl: string) {
  const payload = {
    v: 1,
    base_url: baseUrl,
    access: { client_id: 'abcdef0123456789.access', client_secret: 'f'.repeat(64) },
    device: { id: '0193a1b2-c3db-7000-8111-22223333444b', token: `mai_dev_${'T'.repeat(43)}` },
    name,
  };
  const link = `myai://pair?p=${Buffer.from(JSON.stringify(payload)).toString('base64url')}`;
  return { ...payload, link };
}

async function mockDevices(page: Page, baseUrl = 'https://my-ai.example.com') {
  const devices: Device[] = [];
  await page.route(/\/api\/devices(\/.*)?$/, (route) => {
    const request = route.request();
    const id = decodeURIComponent(new URL(request.url()).pathname.split('/')[3] ?? '');
    if (request.method() === 'POST') {
      const { name } = request.postDataJSON() as { name: string };
      const made = pairing(name, baseUrl);
      devices.unshift({
        id: made.device.id,
        name,
        created_at: Date.now(),
        last_seen_at: null,
        revoked_at: null,
      });
      return route.fulfill({ status: 201, json: made });
    }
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

test('pair a device: the QR, the link and the payload show once; the list then shows it; revoke asks first', async ({
  page,
}) => {
  await mockDevices(page);
  const settings = await openDevices(page);
  await expect(settings.getByText('No devices paired')).toBeVisible();

  await settings.getByRole('button', { name: 'Pair a device' }).click();
  const dialog = page.getByRole('dialog', { name: 'Pair a device' });
  await dialog.getByRole('textbox', { name: /Device name/ }).fill('Pixel 9');
  await dialog.getByRole('button', { name: 'Create pairing' }).click();
  await expect(dialog.getByRole('img', { name: /QR code to pair Pixel 9/ })).toBeVisible();
  await expect(dialog.getByText('This is shown once', { exact: false })).toBeVisible();
  await expect(dialog.locator('.pair__link')).toContainText('myai://pair?p=');
  await expect(dialog.locator('pre')).toContainText('"base_url": "https://my-ai.example.com"');
  await expect(dialog.locator('pre')).toContainText('mai_dev_');

  await dialog.getByRole('button', { name: 'Done' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(settings.getByText('Pixel 9')).toBeVisible();
  await expect(settings.getByText('Never used')).toBeVisible();
  // Closed means gone: the secret is not in the page any more.
  expect(await page.locator('body').innerText()).not.toContain('mai_dev_');

  await settings.getByRole('button', { name: 'Revoke Pixel 9' }).click();
  const confirm = page.getByRole('dialog', { name: 'Revoke this device?' });
  await expect(confirm).toContainText('Pixel 9');
  await confirm.getByRole('button', { name: 'Revoke device' }).click();
  await expect(settings.getByText('Revoked', { exact: true })).toBeVisible();
  await expect(settings.getByRole('button', { name: 'Revoke Pixel 9' })).toHaveCount(0);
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

  test('the pairing dialog fits the screen with the longest name and a long address', async ({
    page,
  }) => {
    await mockDevices(page, `https://${'my-ai-server-with-a-long-name.'.repeat(4)}example.com`);
    await openDevices(page);
    await page.getByRole('button', { name: 'Pair a device' }).click();
    const dialog = page.getByRole('dialog', { name: 'Pair a device' });
    await dialog.getByRole('textbox', { name: /Device name/ }).fill('N'.repeat(80));
    await dialog.getByRole('button', { name: 'Create pairing' }).click();
    const qr = dialog.getByRole('img', { name: /QR code to pair/ });
    await expect(qr).toBeVisible();
    const box = must(await qr.boundingBox(), 'QR box');
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(390);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBe(0);
    const dialogBox = must(await dialog.boundingBox(), 'dialog box');
    expect(dialogBox.x + dialogBox.width).toBeLessThanOrEqual(390);
  });
});
