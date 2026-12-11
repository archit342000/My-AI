import { expect, test, type Page } from '@playwright/test';
import { bareThings, litPixels } from './bare-things';

// The screens that need no saved data (home, every part of settings, logs, the two dead ends), at
// computer, tablet and phone widths, day and night: the page never scrolls sideways, nothing is
// logged as an error, and the sphere's dots give way to everything that stands bare on it (rule book
// 3.3): no lit pixel of its canvas inside the box of any bare thing, which is told to the sphere. The
// devices part is drawn from a list this spec answers itself.

const SCREENS: ReadonlyArray<{
  name: string;
  path: string;
  words?: readonly string[];
  providers?: boolean;
}> = [
  { name: 'home', path: '/', words: ['Hello there', 'How can I help you today?', 'Ready'] },
  { name: 'settings, list of parts', path: '/?settings=list' },
  { name: 'settings', path: '/?settings=chat' },
  { name: 'settings, models', path: '/?settings=models' },
  { name: 'settings, providers', path: '/?settings=providers', providers: true },
  { name: 'settings, a provider', path: '/?settings=providers&provider=p1', providers: true },
  { name: 'settings, new provider', path: '/?settings=providers&form=new' },
  {
    name: 'settings, edit provider',
    path: '/?settings=providers&provider=p1&form=edit',
    providers: true,
  },
  { name: 'settings, personas', path: '/?settings=personas' },
  { name: 'settings, skills', path: '/?settings=skills' },
  { name: 'settings, memory', path: '/?settings=memory' },
  { name: 'settings, devices', path: '/?settings=devices' },
  { name: 'settings, agents', path: '/?settings=agents' },
  { name: 'settings, system', path: '/?settings=system' },
  { name: 'logs', path: '/logs' },
  { name: 'page not found', path: '/no-such-page', words: ['This page does not exist.'] },
  { name: 'chat not found', path: '/chat/no-such-chat', words: ['no longer exists', 'Ready'] },
];

const SIZES = [
  { name: 'computer', width: 1440, height: 900 },
  { name: 'tablet', width: 820, height: 1100 },
  { name: 'phone', width: 390, height: 844 },
] as const;

const THEMES = ['light', 'dark'] as const;

/** Waits until the bare things stop moving (an entrance, a panel sliding), then returns them. */
async function settledBareThings(page: Page) {
  // An entrance or a slide in progress hides things (opacity 0) or moves them: wait for it to end. Asked again
  // at every look, because one can start after the first (the panel's fade when a screen turns open).
  const animationsDone = () =>
    page.waitForFunction(() =>
      document
        .getAnimations()
        .every(
          (a) => a.playState !== 'running' || a.effect?.getComputedTiming().iterations === Infinity,
        ),
    );
  await animationsDone();
  let before = JSON.stringify(await bareThings(page));
  for (let tries = 0; tries < 20; tries++) {
    await page.waitForTimeout(250);
    await animationsDone();
    const now = JSON.stringify(await bareThings(page));
    if (now === before) return bareThings(page);
    before = now;
  }
  throw new Error('The screen never stood still');
}

/**
 * The sphere is told where every bare thing stands, and draws no lit pixel inside any of them: in two
 * frames while it is awake and, on the home screen, in the still frame after it has come to rest.
 */
async function expectDotsGiveWay(
  page: Page,
  alsoAtRest: boolean,
  expectWords: readonly string[] = [],
) {
  // A pointer move wakes the sphere; the rest of the check is timed from it.
  await page.mouse.move(700, 450);
  await page.mouse.move(720, 470);
  const things = await settledBareThings(page);
  // The detector must have found what is on the screen, or an empty list would pass for anything.
  for (const words of expectWords) {
    expect(
      things.map((thing) => thing.what),
      `a bare thing "${words}"`,
    ).toContainEqual(expect.stringContaining(words));
  }
  expect(
    things.filter((thing) => !thing.reported).map((thing) => thing.what),
    'bare things the sphere is not told about (put them in an OnSphere or mark them data-sphere-shape)',
  ).toEqual([]);

  await page.mouse.move(700, 450);
  const first = await litPixels(page, things);
  await page.waitForTimeout(400);
  const second = await litPixels(page, things);
  expect(first.inside).toEqual([]);
  expect(second.inside).toEqual([]);
  // The sphere is drawing: lit pixels elsewhere, and a moving picture while it is awake.
  expect(first.outside).toBeGreaterThan(50);
  expect(second.fingerprint).not.toBe(first.fingerprint);

  if (!alsoAtRest) return;
  // Left alone it is awake for 2.5 s, then eases to a stop (about 5 s in all): a still frame.
  let still = await litPixels(page, things);
  await expect
    .poll(
      async () => {
        const before = still.fingerprint;
        await page.waitForTimeout(500);
        still = await litPixels(page, things);
        return still.fingerprint === before;
      },
      { timeout: 20_000 },
    )
    .toBe(true);
  expect(still.inside).toEqual([]);
}

for (const theme of THEMES) {
  for (const size of SIZES) {
    for (const screen of SCREENS) {
      test(`${screen.name}, ${size.name}, ${theme}: fits, logs no error, gives way to everything bare on it`, async ({
        page,
      }) => {
        const errors: string[] = [];
        page.on('console', (message) => {
          // A 404 for the chat that is not there is the point of that screen.
          if (message.type() === 'error' && !/Failed to load resource/.test(message.text())) {
            errors.push(message.text());
          }
        });
        page.on('pageerror', (error) => errors.push(error.message));
        await page.addInitScript((mode) => localStorage.setItem('my_ai_theme_mode', mode), theme);
        // The devices part draws what the server lists: a signed-in device, one never used, one signed out.
        await page.route(/\/api\/devices$/, (route) =>
          route.fulfill({
            json: [
              {
                id: 'a',
                name: 'Pixel 9',
                created_at: Date.now(),
                last_seen_at: Date.now(),
                revoked_at: null,
              },
              {
                id: 'b',
                name: 'Galaxy Tab S9',
                created_at: Date.now(),
                last_seen_at: null,
                revoked_at: null,
              },
              {
                id: 'c',
                name: 'Pixel 7',
                created_at: Date.now(),
                last_seen_at: null,
                revoked_at: Date.now(),
              },
            ],
          }),
        );
        if (screen.providers) {
          // One provider with two models, answered in the browser (no real provider, no key).
          await page.route('**/api/providers', (route) =>
            route.fulfill({
              json: {
                providers: [
                  {
                    id: 'p1',
                    name: 'openai',
                    kind: 'openai',
                    base_url: 'https://api.openai.com/v1',
                    enabled: true,
                    has_key: true,
                    models: [
                      {
                        provider_id: 'p1',
                        model_id: 'gpt-4o',
                        context_window: 128000,
                        capabilities: { vision: true, tools: true },
                        enabled: true,
                      },
                      {
                        provider_id: 'p1',
                        model_id: 'gpt-4.1',
                        context_window: null,
                        capabilities: null,
                        enabled: false,
                      },
                    ],
                  },
                ],
              },
            }),
          );
        }
        await page.setViewportSize({ width: size.width, height: size.height });
        await page.goto(screen.path);
        await expect(page.locator('#app-root')).toBeVisible();
        await expect(page.locator('.skel')).toHaveCount(0);

        const sideways = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        );
        expect(sideways).toBeLessThanOrEqual(0);
        // A phone's chat top bar has no status light (the thought box and the message box say what is going on).
        const words = (screen.words ?? []).filter(
          (word) =>
            !(size.name === 'phone' && screen.path.startsWith('/chat/') && word === 'Ready'),
        );
        await expectDotsGiveWay(page, screen.path === '/', words);
        expect(errors).toEqual([]);
      });
    }
  }
}

// The session-expired dead end replaces the layout once a request answers 401: the same check.
for (const theme of THEMES) {
  test(`session expired, computer, ${theme}: the dots give way to everything bare on it`, async ({
    page,
  }) => {
    await page.addInitScript((mode) => localStorage.setItem('my_ai_theme_mode', mode), theme);
    await page.route(/\/api\/chats$/, (route) =>
      route.fulfill({ status: 401, json: { error: 'expired' } }),
    );
    await page.goto('/');
    await expect(page.getByText('Your session has expired.')).toBeVisible();
    await expectDotsGiveWay(page, false, ['Your session has expired.']);
  });
}

// The standard asks for solid panels as well: with them the open home screen looks the same.
for (const theme of THEMES) {
  test(`home, computer, ${theme}, solid panels: the dots give way to everything bare on it`, async ({
    page,
  }) => {
    await page.addInitScript((mode) => {
      localStorage.setItem('my_ai_theme_mode', mode);
      localStorage.setItem('my_ai_glass_mode', 'solid');
    }, theme);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/');
    await expect(page.locator('#app-root')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.dataset.glass)).toBe('solid');
    await expectDotsGiveWay(page, true);
  });
}

// In a short window the dots reach up behind the header. The header's words and buttons are on the sphere
// on an open screen, and the sphere must keep giving way to them where they move to: the panel closing and
// opening and the window changing size both move them without changing the header's own size.
test('home, short window: the dots give way to the header after the panel and the window change', async ({
  page,
}) => {
  await page.addInitScript(() => localStorage.setItem('my_ai_theme_mode', 'dark'));
  await page.setViewportSize({ width: 1440, height: 420 });
  await page.goto('/');
  await expect(page.locator('#app-root')).toBeVisible();
  await expectDotsGiveWay(page, false);
  await page.getByRole('button', { name: 'Collapse the panel' }).click();
  await expectDotsGiveWay(page, false);
  await page.getByRole('button', { name: 'Expand the panel' }).click();
  await expectDotsGiveWay(page, false);
  await page.setViewportSize({ width: 1000, height: 420 });
  await expectDotsGiveWay(page, false);
});

// The check has to be able to fail: words that nobody told the sphere about, standing in the middle of it,
// are found, are not reported, and have lit pixels around them.
test('the check finds bare words that the sphere was not told about', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('my_ai_theme_mode', 'dark'));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await expect(page.locator('#app-root')).toBeVisible();
  await page.evaluate(() => {
    const p = document.createElement('p');
    p.textContent = 'a bare line nobody reported';
    p.style.cssText = 'position:fixed;left:300px;top:430px;font-size:40px;margin:0;z-index:5';
    document.body.append(p);
  });
  await page.mouse.move(700, 450);
  const things = await settledBareThings(page);
  const stray = things.filter((thing) => thing.what.includes('nobody reported'));
  expect(stray).toHaveLength(1);
  expect(stray[0]?.reported).toBe(false);
  await expect
    .poll(async () => (await litPixels(page, stray)).inside.length, { timeout: 5_000 })
    .toBeGreaterThan(0);
});
