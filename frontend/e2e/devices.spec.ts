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

test('signed-in devices: the list shows each phone, there is no add action, and sign out asks in the row', async ({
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
    {
      id: '0193a1b2-c3db-7000-8111-22223333444c',
      name: 'Galaxy Tab S9',
      created_at: Date.now(),
      last_seen_at: null,
      revoked_at: null,
    },
  ]);
  const settings = await openDevices(page);
  await expect(settings.getByRole('heading', { name: 'Signed-in devices' })).toBeVisible();
  await expect(settings.getByText('Pixel 9')).toBeVisible();
  await expect(settings.getByText('Never used').first()).toBeVisible();
  await expect(settings.getByRole('button', { name: /add/i })).toHaveCount(0);
  await expect(page.locator('svg[role="img"], .qr')).toHaveCount(0);

  await settings.getByRole('button', { name: 'Sign out Pixel 9' }).click();
  // The row has become the question: no pop-up, Keep has the focus, and the other row is not
  // dimmed.
  await expect(page.getByRole('dialog')).toHaveCount(0);
  const question = settings.getByRole('group', { name: /Sign out Pixel 9\?/ });
  await expect(question).toContainText('It stops syncing at once.');
  await expect(question.getByRole('button', { name: 'Keep' })).toBeFocused();
  await expect(settings.getByRole('button', { name: 'Sign out Galaxy Tab S9' })).toBeEnabled();

  await question.getByRole('button', { name: 'Keep' }).click();
  await expect(question).toHaveCount(0);
  await expect(settings.getByRole('button', { name: 'Sign out Pixel 9' })).toBeFocused();

  await settings.getByRole('button', { name: 'Sign out Pixel 9' }).click();
  await settings
    .getByRole('group', { name: /Sign out Pixel 9\?/ })
    .getByRole('button', { name: 'Sign out' })
    .click();
  await expect(settings.getByText('Signed out', { exact: true })).toBeVisible();
  await expect(settings.getByRole('button', { name: 'Sign out Pixel 9' })).toHaveCount(0);
  await expect(page.getByText('Device signed out')).toBeVisible();
});

test('with no devices the section says so and offers no action', async ({ page }) => {
  await mockDevices(page);
  const settings = await openDevices(page);
  await expect(settings.getByText('No signed-in devices')).toBeVisible();
  await expect(settings.locator('.dev').getByRole('button')).toHaveCount(0);
});

test('a forked chat says so in a notice, and its button opens the original', async ({ page }) => {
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
  await expect(page.getByText('This chat is a fork.')).toBeVisible();
  await expect(page.locator('#chat-title-header')).toHaveText('The fork');
  await page.getByRole('button', { name: 'Open the original' }).click();
  await expect(page).toHaveURL(/\/chat\/orig-1$/);
  await expect(page.getByText('question in The original')).toBeVisible();
  await expect(page.getByText('This chat is a fork.')).toHaveCount(0);
});

test('a fork whose original was deleted has the notice and no button', async ({ page }) => {
  await page.route(/\/api\/chats\/fork-2$/, (route) =>
    route.fulfill({
      json: {
        id: 'fork-2',
        title: 'Orphan',
        is_running: false,
        forked_from: 'uuid-gone',
        forked_from_id: null,
        messages: [{ id: 1, chat_id: 'fork-2', role: 'user', content: 'hi', parent_type: 'main' }],
      },
    }),
  );
  await page.goto('/chat/fork-2');
  await expect(
    page.getByText('The chat it was copied from has been deleted.', { exact: false }),
  ).toBeVisible();
  await expect(page.getByRole('button', { name: 'Open the original' })).toHaveCount(0);
});

test('the fork notice scrolls away with the conversation and does not stick', async ({ page }) => {
  const long = Array.from({ length: 40 }, (_, i) => `Paragraph ${i} of a long answer.`).join(
    '\n\n',
  );
  await page.route(/\/api\/chats\/fork-3$/, (route) =>
    route.fulfill({
      json: {
        id: 'fork-3',
        title: 'Long fork',
        is_running: false,
        forked_from: 'uuid-orig',
        forked_from_id: 'orig-1',
        messages: [
          { id: 1, chat_id: 'fork-3', role: 'user', content: 'Write a lot', parent_type: 'main' },
          {
            id: 2,
            chat_id: 'fork-3',
            role: 'assistant',
            content: long,
            model: 'M',
            parent_type: 'main',
          },
        ],
      },
    }),
  );
  await page.goto('/chat/fork-3');
  await expect(page.locator('.bot-message')).toContainText('Paragraph 39');
  const list = page.locator('#messages');
  const notice = page.locator('.fork-notice');
  // The page follows the newest text while it settles, so scroll to the top until it stays there.
  await expect
    .poll(async () => {
      await list.evaluate((el) => el.scrollTo(0, 0));
      const top = (await list.boundingBox())?.y ?? 0;
      return ((await notice.boundingBox())?.y ?? -1) >= top;
    })
    .toBe(true);
  await list.evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await expect
    .poll(async () => {
      const top = (await list.boundingBox())?.y ?? 0;
      const box = await notice.boundingBox();
      return box ? box.y + box.height <= top + 1 : false;
    })
    .toBe(true);
});

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('the fork notice puts a button sized to its words under the sentence', async ({ page }) => {
    await page.route(/\/api\/chats\/fork-4$/, (route) =>
      route.fulfill({
        json: {
          id: 'fork-4',
          title: 'The fork',
          is_running: false,
          forked_from: 'uuid-orig',
          forked_from_id: 'orig-1',
          messages: [{ id: 1, chat_id: 'fork-4', role: 'user', content: 'hi', parent_type: 'main' }],
        },
      }),
    );
    await page.goto('/chat/fork-4');
    const text = must(await page.locator('.fork-notice .ui-notice__text').boundingBox(), 'text');
    const notice = must(await page.locator('.fork-notice').boundingBox(), 'notice');
    const button = must(
      await page.getByRole('button', { name: 'Open the original' }).boundingBox(),
      'button',
    );
    expect(button.y).toBeGreaterThanOrEqual(text.y + text.height - 1);
    expect(Math.abs(button.x - text.x)).toBeLessThanOrEqual(1);
    expect(button.width).toBeLessThan(notice.width / 2);
  });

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
    // The full-size button of the hand-off (padding 18px each side), not the small one.
    expect(box.width).toBeGreaterThanOrEqual(90);
    // The layout height, not the drawn one: the page may still be settling into place.
    expect(await signOut.evaluate((el) => (el as HTMLElement).offsetHeight)).toBeGreaterThanOrEqual(
      48,
    );
    // The question that replaces the row has two buttons, both full height.
    await signOut.click();
    const heights = await settings
      .getByRole('group')
      .getByRole('button')
      .evaluateAll((els) => els.map((el) => (el as HTMLElement).offsetHeight));
    expect(heights).toHaveLength(2);
    for (const height of heights) expect(height).toBeGreaterThanOrEqual(48);
    await settings.getByRole('button', { name: 'Keep' }).click();
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(390);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBe(0);
  });
});
