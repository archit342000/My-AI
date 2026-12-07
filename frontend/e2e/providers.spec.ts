import { expect, test, type Page } from '@playwright/test';

// The provider and model endpoints are answered in the browser, so no real provider is reached and no
// key leaves the page. The app runs with AUTH_PROVIDER=static (the admin); a user is simulated by
// answering /api/me.

const KEY = 'sk-e2e-distinctive-key';
const USER = { id: 'user-a', email: 'a@test.io', role: 'user' };

const llamacpp = { id: 'p0', name: 'llamacpp', kind: 'llamacpp' };
const MODELS = [
  {
    id: 'Local/Model',
    object: 'model',
    provider: llamacpp,
    model: 'Local/Model',
    context_window: 32768,
    capabilities: { vision: false, tools: true, thinking: true },
    status: { value: 'loaded' },
  },
  {
    id: 'work/gpt-4o',
    object: 'model',
    provider: { id: 'p1', name: 'work', kind: 'openai' },
    model: 'gpt-4o',
    context_window: 128000,
    capabilities: { vision: true, tools: true, thinking: false },
    status: { value: 'available' },
  },
];

interface Seen {
  created: unknown[];
  keys: Array<{ path: string; body: unknown }>;
}

async function stubRegistry(page: Page): Promise<Seen> {
  const seen: Seen = { created: [], keys: [] };
  let providers: unknown[] = [];
  await page.route('**/api/models/', (route) => route.fulfill({ json: { data: MODELS } }));
  await page.route('**/api/providers', async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      seen.created.push(body);
      const provider = { id: 'p1', ...body, has_key: false, models: [] };
      providers = [...providers, provider];
      return route.fulfill({ json: provider });
    }
    return route.fulfill({ json: { providers } });
  });
  await page.route('**/api/providers/p1/key', async (route) => {
    seen.keys.push({
      path: new URL(route.request().url()).pathname,
      body: route.request().postDataJSON(),
    });
    providers = (providers as Array<Record<string, unknown>>).map((p) => ({ ...p, has_key: true }));
    return route.fulfill({ json: providers[0] });
  });
  await page.route('**/api/providers/p1/test', (route) =>
    route.fulfill({ json: { ok: true, message: 'work accepted the request.', model_count: 4 } }),
  );
  return seen;
}

test('an admin adds a provider with a key, tests it, and the picker is grouped by provider', async ({
  page,
}) => {
  const seen = await stubRegistry(page);
  await page.goto('/?settings=providers');
  const settings = page.getByRole('region', { name: 'Settings' });
  await expect(settings.getByRole('heading', { name: 'Providers', exact: true })).toBeVisible();
  await settings.getByRole('button', { name: 'New provider' }).click();
  await settings.getByLabel(/^Name/).fill('work');
  await settings.getByLabel(/^Address/).fill('https://api.openai.com/v1');
  await settings.getByLabel(/^Key/).fill(KEY);
  await settings.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(settings.getByText('Key set')).toBeVisible();
  expect(seen.created).toEqual([
    { name: 'work', kind: 'openai', base_url: 'https://api.openai.com/v1', enabled: true },
  ]);
  expect(seen.keys).toEqual([{ path: '/api/providers/p1/key', body: { key: KEY } }]);
  await expect(page.locator('body')).not.toContainText(KEY);

  await settings.getByRole('button', { name: 'Test work' }).click();
  await expect(settings.getByText('work accepted the request. 4 models found.')).toBeVisible();

  await settings.getByRole('button', { name: 'Chat', exact: true }).click();
  await settings.getByRole('combobox', { name: 'Model', exact: true }).click();
  const list = page.getByRole('listbox');
  await expect(list.getByText('llamacpp', { exact: true })).toBeVisible();
  await expect(list.getByText('work', { exact: true })).toBeVisible();
  await expect(list.getByText('128K context · vision · tools')).toBeVisible();
});

test('a user has no Providers part and still gets the grouped picker', async ({ page }) => {
  await page.route('/api/me', (route) => route.fulfill({ json: USER }));
  await page.route('**/api/models/', (route) => route.fulfill({ json: { data: MODELS } }));
  let asked = false;
  await page.route('**/api/providers', (route) => {
    asked = true;
    return route.fulfill({ status: 403, json: { error: 'Admin only.' } });
  });
  await page.goto('/?settings=chat');
  const settings = page.getByRole('region', { name: 'Settings' });
  await expect(
    settings
      .getByRole('navigation', { name: 'Settings sections' })
      .getByRole('button', { name: 'Providers' }),
  ).toHaveCount(0);
  await settings.getByRole('combobox', { name: 'Model', exact: true }).click();
  await expect(page.getByRole('listbox').getByText('128K context · vision · tools')).toBeVisible();
  expect(asked).toBe(false);
});
