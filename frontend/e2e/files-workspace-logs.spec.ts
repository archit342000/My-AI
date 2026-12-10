import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';

// Files, Workspace, Logs and the dead ends (MA-145): what asks first, what scrolls where, and what a
// session that has ended leaves on screen. Data is answered by the page, so nothing here is saved.

const ADMIN = { id: 'admin', email: 'a@test.io', role: 'admin' };
const USER = { id: 'user-a', email: 'u@test.io', role: 'user' };

async function actAs(page: Page, user: typeof ADMIN) {
  await page.route('/api/me', (route) => route.fulfill({ json: user }));
}

async function mockWorkspace(page: Page, chats: unknown[]) {
  await page.route(/\/api\/chats\/workspaces$/, (route) =>
    route.request().method() === 'GET'
      ? route.fulfill({ json: [{ id: 'w1', name: 'Research', icon: null }] })
      : route.fallback(),
  );
  await page.route(/\/api\/chats$/, (route) =>
    route.request().method() === 'GET' ? route.fulfill({ json: chats }) : route.fallback(),
  );
  await page.route(/\/api\/file_systems(\?.*)?$/, (route) =>
    route.fulfill({ json: { file_systems: [], root: 'workspace/' } }),
  );
}

test('deleting a workspace asks first, saying what goes and that it cannot be undone', async ({
  page,
}) => {
  await actAs(page, ADMIN);
  await mockWorkspace(page, [
    { id: 'c1', title: 'Paper draft', workspace_id: 'w1', timestamp: 1700000000 },
  ]);
  let deleted = 0;
  await page.route(/\/api\/chats\/workspaces\/w1$/, (route) => {
    if (route.request().method() === 'DELETE') deleted += 1;
    return route.fulfill({ json: { success: true } });
  });
  await page.goto('/workspace/w1');
  await expect(page.getByRole('heading', { name: 'Research' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'New chat here' })).toBeVisible();
  await page.getByRole('button', { name: 'More for this workspace' }).click();
  await page.getByRole('menuitem', { name: 'Delete workspace' }).click();
  const dialog = page.getByRole('dialog', { name: 'Delete this workspace?' });
  await expect(dialog).toContainText('Its chats stay');
  await expect(dialog).toContainText('cannot be undone');
  expect(deleted).toBe(0);
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  expect(deleted).toBe(0);
});

test('an empty workspace has one action', async ({ page }) => {
  await actAs(page, ADMIN);
  await mockWorkspace(page, []);
  await page.goto('/workspace/w1');
  await expect(page.getByText('Nothing in this workspace yet')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start a chat here' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'New chat here' })).toHaveCount(0);
});

test('a user who is not the administrator gets the dead end in place of the logs', async ({
  page,
}) => {
  await actAs(page, USER);
  await page.goto('/logs');
  await expect(page.getByText('Not available')).toBeVisible();
  await expect(page.getByText('The logs are only available to the administrator.')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Go home' })).toBeVisible();
});

const LOGS = Array.from({ length: 6 }, (_, i) => ({
  timestamp: `2026-11-10T14:0${i}:31`,
  method: 'POST',
  url: `/v1/chat/with/a/rather/long/path/${i}`,
  status: i === 3 ? 500 : 200,
  chat_id: 'c9',
}));

async function mockLogs(page: Page) {
  await page.route(/\/api\/logs\//, (route) => route.fulfill({ json: LOGS }));
  await page.route(/\/api\/logs(\?.*)?$/, (route) => route.fulfill({ json: LOGS }));
}

test.describe('Logs on a 1024 px screen', () => {
  test.use({ viewport: { width: 1024, height: 900 } });

  test('the table scrolls sideways in its own box and the page does not', async ({ page }) => {
    await actAs(page, ADMIN);
    await mockLogs(page);
    await page.goto('/logs');
    const box = page.getByTestId('logs-table');
    await expect(box).toBeVisible();
    const sizes = await box.evaluate((el) => ({ scroll: el.scrollWidth, client: el.clientWidth }));
    expect(sizes.scroll).toBeGreaterThan(sizes.client);
    const page_ = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      client: document.documentElement.clientWidth,
    }));
    expect(page_.scroll).toBeLessThanOrEqual(page_.client);
    await expect(box.getByText('Failed')).toBeVisible();
  });
});

test.describe('Logs on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('are ruled rows, and the page does not scroll sideways', async ({ page }) => {
    await actAs(page, ADMIN);
    await mockLogs(page);
    await page.goto('/logs');
    await expect(page.getByRole('list', { name: 'Entries' })).toBeVisible();
    await expect(page.getByTestId('logs-table')).toBeHidden();
    const w = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      client: document.documentElement.clientWidth,
    }));
    expect(w.scroll).toBeLessThanOrEqual(w.client);
    // everything that can be pressed is a touch target (48 px) on a phone
    const small = await page.evaluate(() =>
      [...document.querySelectorAll('.logs-page button, .logs-page input')]
        .filter((el) => el.getClientRects().length > 0)
        .map((el) => ({
          name: el.getAttribute('aria-label') ?? el.tagName,
          box: el.getBoundingClientRect(),
        }))
        .filter((e) => e.box.height < 47.5 || e.box.width < 47.5)
        .map((e) => `${e.name} ${Math.round(e.box.width)}x${Math.round(e.box.height)}`),
    );
    expect(small).toEqual([]);
  });
});

test('a session that has ended leaves the dead end and no navigation', async ({ page }) => {
  await actAs(page, ADMIN);
  await mockWorkspace(page, []);
  await page.goto('/');
  await expect(page.locator('#sidebar')).toBeVisible();
  // Any later request that answers 401 ends the session.
  await page.route(/\/api\/chats$/, (route) =>
    route.fulfill({ status: 401, json: { error: 'expired' } }),
  );
  await page.reload();
  await expect(page.getByText('Your session has expired.')).toBeVisible();
  await expect(page.locator('#sidebar')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Reload' })).toBeVisible();
});

test.describe('Workspace on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('its buttons and rows are touch targets and nothing scrolls sideways', async ({ page }) => {
    await actAs(page, ADMIN);
    await mockWorkspace(page, [
      { id: 'c1', title: 'Paper draft', workspace_id: 'w1', timestamp: 1700000000 },
    ]);
    await page.goto('/workspace/w1');
    await expect(page.getByRole('heading', { name: 'Research' })).toBeVisible();
    const small = await page.evaluate(() =>
      [...document.querySelectorAll('.workspace-view .ws-head button, .workspace-view .ui-row')]
        .filter((el) => el.getClientRects().length > 0)
        .map((el) => ({
          name: el.getAttribute('aria-label') ?? el.textContent ?? el.tagName,
          box: el.getBoundingClientRect(),
        }))
        .filter((e) => e.box.height < 47.5 || e.box.width < 47.5)
        .map((e) => `${e.name} ${Math.round(e.box.width)}x${Math.round(e.box.height)}`),
    );
    expect(small).toEqual([]);
    const w = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      client: document.documentElement.clientWidth,
    }));
    expect(w.scroll).toBeLessThanOrEqual(w.client);
  });
});

test('restoring a version asks first and restores nothing until it is confirmed', async ({
  page,
}) => {
  await actAs(page, ADMIN);
  const chat = JSON.parse(
    readFileSync(
      fileURLToPath(new URL('../src/test/fixtures/api/chat-plain.json', import.meta.url)),
      'utf8',
    ),
  ) as Record<string, unknown>;
  const file = {
    id: 'f1',
    title: 'notes.md',
    filename: 'notes.md',
    type: 'file',
    language: 'markdown',
  };
  await page.route(/\/api\/chats$/, (route) =>
    route.fulfill({ json: [{ id: 'c1', title: 'Notes', timestamp: 1700000000 }] }),
  );
  await page.route(/\/api\/chats\/workspaces$/, (route) => route.fulfill({ json: [] }));
  await page.route(/\/api\/chats\/c1(\?.*)?$/, (route) =>
    route.fulfill({ json: { ...chat, id: 'c1', title: 'Notes' } }),
  );
  await page.route(/\/api\/file_systems(\?.*)?$/, (route) =>
    route.fulfill({ json: { file_systems: [file], root: '' } }),
  );
  await page.route(/\/api\/file_systems\/f1\?/, (route) =>
    route.fulfill({ json: { ...file, content: '# Notes\n' } }),
  );
  await page.route(/\/api\/file_systems\/f1\/current-version/, (route) =>
    route.fulfill({ json: { current_version: 2 } }),
  );
  await page.route(/\/api\/file_systems\/f1\/versions\?/, (route) =>
    route.fulfill({
      json: {
        versions: [
          { version_number: 2, timestamp: 1700000200, author: 'user', comment: '' },
          { version_number: 1, timestamp: 1700000100, author: 'assistant', comment: 'First draft' },
        ],
      },
    }),
  );
  await page.route(/\/api\/file_systems\/f1\/versions\/1(\?.*)?$/, (route) =>
    route.fulfill({ json: { version_number: 1, content: '# First\n' } }),
  );
  let restored = 0;
  await page.route(/\/api\/file_systems\/f1\/versions\/1\/restore/, (route) => {
    restored += 1;
    return route.fulfill({ json: { success: true } });
  });
  await page.goto('/chat/c1');
  await page.getByRole('button', { name: 'Files', exact: true }).first().click();
  await page.getByRole('button', { name: /^notes.md/ }).click();
  await page.getByRole('button', { name: 'Version history' }).click();
  // The newest earlier version (First draft) is picked at once, so Restore waits in the window's foot.
  await expect(page.getByRole('button', { name: /First draft/ })).toHaveAttribute('aria-current', 'true');
  await page.getByRole('button', { name: 'Restore', exact: true }).click();
  const ask = page.getByRole('dialog', { name: 'Restore this version?' });
  await expect(ask).toBeVisible();
  expect(restored).toBe(0);
  await ask.getByRole('button', { name: 'Cancel' }).click();
  expect(restored).toBe(0);
  await page.getByRole('button', { name: 'Restore', exact: true }).click();
  await page
    .getByRole('dialog', { name: 'Restore this version?' })
    .getByRole('button', { name: 'Restore version' })
    .click();
  await expect.poll(() => restored).toBe(1);
});
