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
  removedKeys: number;
  modelPatches: unknown[];
}

type Stub = Record<string, unknown>;

/** The registry as a stateful stub: one provider can be added, tested, refreshed, edited and its key removed. */
async function stubRegistry(page: Page, initial: Stub[] = []): Promise<Seen> {
  const seen: Seen = { created: [], keys: [], removedKeys: 0, modelPatches: [] };
  let providers: Stub[] = initial;
  const patch = (id: string, change: Stub) => {
    providers = providers.map((p) => (p.id === id ? { ...p, ...change } : p));
  };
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
    if (route.request().method() === 'DELETE') {
      seen.removedKeys += 1;
      patch('p1', { has_key: false });
    } else {
      seen.keys.push({
        path: new URL(route.request().url()).pathname,
        body: route.request().postDataJSON(),
      });
      patch('p1', { has_key: true });
    }
    return route.fulfill({ json: providers[0] });
  });
  await page.route('**/api/providers/p1/test', (route) =>
    route.fulfill({ json: { ok: true, message: 'work accepted the request.', model_count: 4 } }),
  );
  await page.route('**/api/providers/p1/refresh', (route) => {
    patch('p1', {
      models: [
        {
          provider_id: 'p1',
          model_id: 'gpt-5',
          context_window: null,
          capabilities: null,
          enabled: false,
        },
      ],
    });
    return route.fulfill({
      json: {
        ok: true,
        added: ['gpt-5'],
        updated: [],
        unchanged: 0,
        missing: [],
        skipped: 0,
        models: [],
      },
    });
  });
  await page.route('**/api/providers/p1/models/**', (route) => {
    seen.modelPatches.push(route.request().postDataJSON());
    return route.fulfill({ json: {} });
  });
  await page.route('**/api/providers/p1', async (route) => {
    if (route.request().method() === 'PATCH') {
      patch('p1', route.request().postDataJSON() as Stub);
    }
    return route.fulfill({ json: providers[0] });
  });
  return seen;
}

test('an admin adds a provider with a key, opens it, tests and refreshes it, and the picker is grouped by provider', async ({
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
  await expect
    .poll(() => seen.created)
    .toEqual([
      { name: 'work', kind: 'openai', base_url: 'https://api.openai.com/v1', enabled: true },
    ]);
  await expect
    .poll(() => seen.keys)
    .toEqual([{ path: '/api/providers/p1/key', body: { key: KEY } }]);
  await expect(page.locator('body')).not.toContainText(KEY);

  // The list: a row opens the provider's page in place of the list, under a trail.
  await settings.getByRole('button', { name: /work/ }).click();
  await expect(page).toHaveURL(/provider=p1/);
  await expect(settings.getByRole('navigation', { name: 'You are here' })).toBeVisible();
  await expect(settings.getByText('Set', { exact: true })).toBeVisible();

  await settings.getByRole('button', { name: 'Test connection' }).click();
  await expect(settings.getByText('work accepted the request. 4 models found.')).toBeVisible();

  await settings.getByRole('button', { name: 'Refresh models' }).click();
  await expect(settings.getByText('Added 1.')).toBeVisible();
  await expect(settings.getByText('New', { exact: true })).toBeVisible();

  // A model opens in place and applies at once.
  await settings.getByRole('button', { name: /^gpt-5/ }).click();
  await settings.locator('.prov-fold').getByRole('switch', { name: 'Vision' }).click();
  await expect.poll(() => seen.modelPatches.length).toBe(1);

  await settings.getByRole('link', { name: 'Providers' }).click();
  await expect(settings.getByRole('button', { name: 'New provider' })).toBeVisible();

  await settings
    .getByRole('navigation', { name: 'Settings sections' })
    .getByRole('button', { name: 'Chat', exact: true })
    .click();
  await settings.getByRole('combobox', { name: 'Model', exact: true }).click();
  const list = page.getByRole('listbox');
  await expect(list.getByText('llamacpp', { exact: true })).toBeVisible();
  await expect(list.getByText('work', { exact: true })).toBeVisible();
  await expect(list.getByText('128k context · vision · tools')).toBeVisible();
});

test("the server's own provider has no Key or Refresh and no address of its own and an edit form of the name only; a failed test offers Try again; no models yet reads plainly", async ({
  page,
}) => {
  await stubRegistry(page, [
    {
      id: 'p0',
      name: 'llamacpp',
      kind: 'llamacpp',
      base_url: '',
      enabled: true,
      has_key: false,
      models: [
        {
          provider_id: 'p0',
          model_id: 'Local/Model',
          context_window: 32768,
          capabilities: null,
          enabled: true,
        },
      ],
    },
    {
      id: 'p1',
      name: 'mistral',
      kind: 'openai',
      base_url: 'https://api.mistral.ai/v1',
      enabled: true,
      has_key: false,
      models: [],
    },
  ]);
  await page.route('**/api/providers/p1/test', (route) =>
    route.fulfill({
      json: { ok: false, message: 'mistral is unavailable right now. Try again later.' },
    }),
  );
  await page.goto('/?settings=providers');
  const settings = page.getByRole('region', { name: 'Settings' });
  await settings.getByRole('button', { name: /^llamacpp/ }).click();
  const part = settings.locator('#settings-providers');
  await expect(part.getByRole('button', { name: 'Test connection' })).toBeVisible();
  await expect(part.getByRole('button', { name: 'Refresh models' })).toHaveCount(0);
  // The address itself is not shown: the row says who sets it.
  await expect(part.getByText('Set by the server')).toBeVisible();
  await expect(part.getByText('Key', { exact: true })).toHaveCount(0);
  await part.getByRole('button', { name: 'Edit provider' }).click();
  await expect(part.getByRole('form').getByRole('textbox')).toHaveCount(1);
  await part.getByRole('button', { name: 'Cancel' }).click();
  await part.getByRole('link', { name: 'Providers' }).click();

  await part.getByRole('button', { name: /^mistral/ }).click();
  await expect(part.getByText('None', { exact: true })).toBeVisible();
  await expect(part.getByText('No models yet. Refresh the list to fetch them.')).toBeVisible();
  await part.getByRole('button', { name: 'Test connection' }).click();
  await expect(part.getByText('mistral is unavailable right now. Try again later.')).toBeVisible();
  await expect(part.getByRole('button', { name: 'Try again' })).toBeVisible();
  await expect(page.getByText('Retry')).toHaveCount(0);
});

test("the Models part is grouped by provider, a provider's model has no button, search finds a provider, the last row opens Providers", async ({
  page,
}) => {
  await stubRegistry(page);
  await page.goto('/?settings=models');
  const part = page.getByRole('region', { name: 'Settings' }).locator('#settings-models');
  await expect(part.getByRole('heading', { level: 3, name: 'llamacpp' })).toBeVisible();
  await expect(part.getByRole('heading', { level: 3, name: 'work' })).toBeVisible();
  const remote = part.getByText('work/gpt-4o').locator('xpath=ancestor::*[@role="listitem"][1]');
  await expect(remote.getByRole('button')).toHaveCount(0);
  await expect(remote).toContainText('Available');
  await expect(remote).toContainText('128k context');
  await part.getByLabel('Search models or providers').fill('work');
  await expect(part.getByText('Local/Model')).toHaveCount(0);
  await part.getByRole('button', { name: /^Providers/ }).click();
  await expect(page).toHaveURL(/settings=providers/);
});

test('removing a key asks first in a pop-up and the red button is only in it', async ({ page }) => {
  const seen = await stubRegistry(page, [
    {
      id: 'p1',
      name: 'work',
      kind: 'openai',
      base_url: 'https://api.openai.com/v1',
      enabled: true,
      has_key: true,
      models: [],
    },
  ]);
  await page.goto('/?settings=providers&provider=p1&form=edit');
  const settings = page.getByRole('region', { name: 'Settings' });
  await settings.getByRole('button', { name: 'Remove key' }).click();
  const dialog = page.getByRole('dialog', { name: 'Remove this key?' });
  await expect(dialog).toContainText('This cannot be undone.');
  expect(seen.removedKeys).toBe(0);
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await settings.getByRole('button', { name: 'Remove key' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove key' }).click();
  await expect.poll(() => seen.removedKeys).toBe(1);
});

test('on a phone no pressable on a provider screen is under 48 tall', async ({ page }) => {
  await stubRegistry(page, [
    {
      id: 'p1',
      name: 'work',
      kind: 'openai',
      base_url: 'https://api.openai.com/v1',
      enabled: true,
      has_key: true,
      models: [
        {
          provider_id: 'p1',
          model_id: 'gpt-5',
          context_window: 1000,
          capabilities: null,
          enabled: true,
        },
      ],
    },
  ]);
  await page.setViewportSize({ width: 390, height: 844 });
  const small = () =>
    page.evaluate(() =>
      [...document.querySelectorAll('button, [role=switch], [role=checkbox], [role=radio], input')]
        .map((el) => [el, el.getBoundingClientRect()] as const)
        .filter(([, r]) => r.width > 0 && r.height > 0 && r.height < 48)
        .map(
          ([el, r]) =>
            `${el.tagName}:${(el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 24)}:${Math.round(r.height)}`,
        ),
    );
  for (const address of ['', '&provider=p1', '&form=new', '&provider=p1&form=edit']) {
    await page.goto(`/?settings=providers${address}`);
    await page.getByRole('region', { name: 'Settings' }).locator('#settings-providers').waitFor();
    await page.waitForTimeout(600);
    expect(await small(), `providers${address}`).toEqual([]);
  }
  await page.goto('/?settings=providers&provider=p1');
  await page.getByRole('button', { name: /^gpt-5/ }).click();
  expect(await small(), 'a model opened').toEqual([]);
});

test('on a phone a provider is a screen of its own with its name in the top bar, Edit as an icon and Back', async ({
  page,
}) => {
  await stubRegistry(page, [
    {
      id: 'p1',
      name: 'work',
      kind: 'openai',
      base_url: 'https://api.openai.com/v1',
      enabled: true,
      has_key: false,
      models: [],
    },
  ]);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/?settings=providers');
  const settings = page.getByRole('region', { name: 'Settings' });
  await settings.getByRole('button', { name: /work/ }).click();
  await expect(settings.getByRole('heading', { level: 1, name: 'work' })).toBeVisible();
  await expect(settings.getByText('None', { exact: true })).toBeVisible();
  const edit = settings.getByRole('button', { name: 'Edit provider' });
  const box = await edit.boundingBox();
  expect(box).not.toBeNull();
  expect(box?.height).toBeGreaterThanOrEqual(48);
  expect(box?.width).toBeGreaterThanOrEqual(48);
  await settings.getByRole('button', { name: 'Back' }).click();
  await expect(settings.getByRole('heading', { level: 1, name: 'Providers' })).toBeVisible();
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
  await expect(page.getByRole('listbox').getByText('128k context · vision · tools')).toBeVisible();
  expect(asked).toBe(false);
});
