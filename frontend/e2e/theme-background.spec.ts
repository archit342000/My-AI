import { expect, test, type Page } from '@playwright/test';

// The theme is applied before first paint, and the library's sphere is drawn in both themes: at the strength each
// screen asks for, resting when left alone and waking when touched.

async function recordThemeAtFirstRender(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as {
      __darkAtFirstRender?: boolean;
      __themeAtFirstRender?: string;
      __glassAtFirstRender?: string;
    };
    const watch = new MutationObserver(() => {
      const root = document.getElementById('root');
      if (root && root.childElementCount > 0 && w.__darkAtFirstRender === undefined) {
        w.__darkAtFirstRender = document.documentElement.classList.contains('dark');
        w.__themeAtFirstRender = document.documentElement.dataset.theme;
        w.__glassAtFirstRender = document.documentElement.dataset.glass;
        watch.disconnect();
      }
    });
    watch.observe(document, { childList: true, subtree: true });
  });
}

async function setTheme(page: Page, mode: 'light' | 'dark') {
  await page.addInitScript((value) => localStorage.setItem('my_ai_theme_mode', value), mode);
}

test('with the dark theme saved, <html> is dark before the app renders anything', async ({
  page,
}) => {
  await setTheme(page, 'dark');
  await recordThemeAtFirstRender(page);
  await page.goto('/');
  await expect(page.locator('#root > *').first()).toBeVisible();
  expect(
    await page.evaluate(
      () => (window as unknown as { __darkAtFirstRender?: boolean }).__darkAtFirstRender,
    ),
  ).toBe(true);
});

test('data-theme and data-glass are set before the app renders, from the saved choices', async ({
  page,
}) => {
  await setTheme(page, 'dark');
  await page.addInitScript(() => localStorage.setItem('my_ai_glass_mode', 'solid'));
  await recordThemeAtFirstRender(page);
  await page.goto('/');
  await expect(page.locator('#root > *').first()).toBeVisible();
  const first = await page.evaluate(() => {
    const w = window as unknown as { __themeAtFirstRender?: string; __glassAtFirstRender?: string };
    return { theme: w.__themeAtFirstRender, glass: w.__glassAtFirstRender };
  });
  expect(first).toEqual({ theme: 'dark', glass: 'solid' });
  // The shared values are in force: the near-black night.
  expect(
    await page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor),
  ).toBe('rgb(7, 7, 8)');
});

const canvasHasPixels = (page: Page) =>
  page.evaluate(() => {
    const canvas = document.querySelector('.sphere__dots') as HTMLCanvasElement | null;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return false;
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    for (let i = 3; i < data.length; i += 4) if ((data[i] ?? 0) > 0) return true;
    return false;
  });

test('solid panels: nothing on the page blurs what is behind it', async ({ page }) => {
  const blurred = () =>
    page.evaluate(
      () =>
        [...document.querySelectorAll('*')].filter((el) => {
          const style = getComputedStyle(el);
          return style.backdropFilter !== 'none' && style.backdropFilter !== '';
        }).length,
    );
  await page.goto('/');
  await expect(page.locator('#sidebar')).toBeVisible();
  expect(await blurred(), 'frosted is the default here, so something blurs').toBeGreaterThan(0);

  await page.evaluate(() => localStorage.setItem('my_ai_glass_mode', 'solid'));
  await page.reload();
  await expect(page.locator('#sidebar')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.dataset.glass)).toBe('solid');
  expect(await blurred()).toBe(0);
});

test('a browser that cannot blur gets solid panels by itself', async ({ page }) => {
  await page.addInitScript(() => {
    const real = CSS.supports.bind(CSS);
    CSS.supports = ((a: string, b?: string) =>
      /backdrop-filter/.test(a)
        ? false
        : b === undefined
          ? real(a)
          : real(a, b)) as typeof CSS.supports;
  });
  await page.goto('/');
  await expect(page.locator('#root > *').first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.dataset.glass)).toBe('solid');
});

test('with no saved theme the page follows the system setting', async ({ page }) => {
  for (const scheme of ['dark', 'light'] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto('/');
    await expect(page.locator('#root > *').first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe(scheme);
  }
});

test('the three typefaces come from the app, and no font host is contacted', async ({ page }) => {
  // Any font file, or anything at all from a font host, that does not come from the app itself.
  const fontHosts: string[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url());
    const foreignFont =
      request.resourceType() === 'font' && url.origin !== new URL(page.url()).origin;
    if (foreignFont || /fonts\.(googleapis|gstatic)\.com/.test(url.host))
      fontHosts.push(request.url());
  });
  await page.goto('/');
  await expect(page.locator('#root > *').first()).toBeVisible();
  const loaded = await page.evaluate(async () => {
    const families = ['Sora', 'Instrument Sans', 'JetBrains Mono'];
    await Promise.all(families.map((family) => document.fonts.load(`16px "${family}"`)));
    return families.filter((family) =>
      [...document.fonts].some(
        (face) => face.family.replace(/"/g, '') === family && face.status === 'loaded',
      ),
    );
  });
  expect(loaded).toEqual(['Sora', 'Instrument Sans', 'JetBrains Mono']);
  expect(await page.evaluate(() => getComputedStyle(document.body).fontFamily)).toContain(
    'Instrument Sans',
  );
  expect(fontHosts).toEqual([]);
});

test('at night the sphere is at full strength on home and dimmed behind a chat, with stars', async ({
  page,
}) => {
  // Waits for the layers, then reads how strongly each one shows.
  const strength = async () => {
    await expect(page.locator('.sphere__stars')).toHaveCount(1);
    return page.evaluate(() => ({
      sphere: Number(getComputedStyle(document.querySelector('.sphere__dots') as Element).opacity),
      stars: Number(getComputedStyle(document.querySelector('.sphere__stars') as Element).opacity),
    }));
  };
  await setTheme(page, 'dark');
  await page.route(/\/api\/chats\/theme1$/, (r) =>
    r.fulfill({ json: { id: 'theme1', title: 't', is_running: false, messages: [] } }),
  );
  await page.goto('/');
  await expect(page.locator('#root > *').first()).toBeVisible();
  await expect.poll(async () => (await strength()).sphere).toBe(1);
  expect((await strength()).stars).toBe(1);
  // A screen that says nothing is a reading screen: the chat shows no more than reading strength,
  // which also proves that <html> starts with data-dim="read" (an unset dim would follow the scroll, open).
  await page.goto('/chat/theme1');
  await expect.poll(async () => (await strength()).sphere).toBeCloseTo(0.6, 2);
});

test('the settings page over home and a dead end each show the strength their screen asks for', async ({
  page,
}) => {
  const sphere = () =>
    page.evaluate(() =>
      Number(getComputedStyle(document.querySelector('.sphere__dots') as Element).opacity),
    );
  await setTheme(page, 'dark');
  // The settings page lies over home: a reading screen.
  await page.goto('/?settings=chat');
  await expect(page.locator('.sphere__dots')).toHaveCount(1);
  await expect.poll(sphere).toBeCloseTo(0.6, 2);
  // A dead end is an open screen.
  await page.goto('/no-such-page');
  await expect(page.locator('.dead-end')).toBeVisible();
  await expect.poll(sphere).toBe(1);
});

test('on a phone every strength is weaker by the phone factor', async ({ page }) => {
  await setTheme(page, 'dark');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.locator('.sphere__dots')).toHaveCount(1);
  // Open strength 1 at night, times the phone factor 0.6.
  await expect
    .poll(() =>
      page.evaluate(() =>
        Number(getComputedStyle(document.querySelector('.sphere__dots') as Element).opacity),
      ),
    )
    .toBeCloseTo(0.6, 2);
});

test('by day there are no stars', async ({ page }) => {
  await setTheme(page, 'light');
  await page.goto('/');
  await expect(page.locator('.sphere__stars')).toHaveCount(1);
  await expect
    .poll(() =>
      page.evaluate(() =>
        Number(getComputedStyle(document.querySelector('.sphere__stars') as Element).opacity),
      ),
    )
    .toBe(0);
});

/** The sphere's canvas as an image string, to tell a moving sphere from a still one. */
const snapshot = (page: Page) =>
  page.evaluate(() => (document.querySelector('.sphere__dots') as HTMLCanvasElement).toDataURL());

/**
 * Waits until the sphere has come to a stop: two looks 500 ms apart are the same. It is awake for 2.5 s
 * after the last touch and then eases down (about 5 s in all); a press or a send adds a ripple that
 * runs for about 8 s first, so after one of those the timeout is longer.
 */
async function expectResting(page: Page, timeout = 20_000) {
  await expect
    .poll(
      async () => {
        const before = await snapshot(page);
        await page.waitForTimeout(500);
        return before === (await snapshot(page));
      },
      { timeout },
    )
    .toBe(true);
}

test('less motion: the sphere is drawn once and stands still', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await expect.poll(() => canvasHasPixels(page)).toBe(true);
  // The sphere draws one more still frame when the words it gives way to are reported: wait for it.
  await expectResting(page, 10_000);
  const before = await snapshot(page);
  await page.mouse.move(300, 300);
  await page.mouse.move(900, 500);
  await page.waitForTimeout(800);
  expect(await snapshot(page)).toBe(before);
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
});

/** The dot colours the page's tokens give, and how many opaque canvas pixels are (nearly) one of them. */
const dotColours = (page: Page) =>
  page.evaluate(() => {
    const style = getComputedStyle(document.documentElement);
    const probe = document.createElement('i');
    const rgb = (colour: string) => {
      probe.style.color = colour;
      document.body.append(probe);
      const value = getComputedStyle(probe).color;
      probe.remove();
      return value.match(/\d+/g)!.slice(0, 3).map(Number);
    };
    const palette = [1, 2, 3, 4, 5].map((n) => rgb(style.getPropertyValue(`--dot-${n}`).trim()));
    const canvas = document.querySelector('.sphere__dots') as HTMLCanvasElement;
    const { data } = canvas.getContext('2d')!.getImageData(0, 0, canvas.width, canvas.height);
    let near = 0;
    let far = 0;
    for (let i = 0; i < data.length; i += 4) {
      if ((data[i + 3] ?? 0) < 200) continue;
      const distance = Math.min(
        ...palette.map((p) =>
          Math.hypot(p[0]! - data[i]!, p[1]! - data[i + 1]!, p[2]! - data[i + 2]!),
        ),
      );
      if (distance < 12) near++;
      else far++;
    }
    return { theme: document.documentElement.dataset.theme, palette: palette.join(), near, far };
  });

test('the dots wear the colours of the theme, and follow it when it changes while the sphere runs', async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: 'light' });
  await page.goto('/');
  await expect.poll(() => canvasHasPixels(page)).toBe(true);
  await page.mouse.move(300, 300);
  await page.waitForTimeout(800);
  const day = await dotColours(page);
  // The operating system changes its setting while the app runs (the theme is "follow the system").
  await page.emulateMedia({ colorScheme: 'dark' });
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark');
  await page.mouse.move(320, 320);
  await page.waitForTimeout(1500);
  const night = await dotColours(page);
  await page.emulateMedia({ colorScheme: 'light' });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.dataset.theme))
    .toBe('light');
  await page.mouse.move(340, 340);
  await page.waitForTimeout(1500);
  const dayAgain = await dotColours(page);
  expect([day.theme, night.theme, dayAgain.theme]).toEqual(['light', 'dark', 'light']);
  expect(night.palette).not.toBe(day.palette);
  expect(dayAgain.palette).toBe(day.palette);
  // Nearly every opaque pixel is one of the theme's dot colours, in each of the three looks.
  for (const look of [day, night, dayAgain]) expect(look.near).toBeGreaterThan(look.far * 3);
});

test('left alone the sphere moves, then comes to rest, and a pointer wakes it', async ({
  page,
}) => {
  await page.goto('/');
  await expect.poll(() => canvasHasPixels(page)).toBe(true);
  // Awake: it moves. (Only a pointer move: unlike a press, it adds no ripple to wait out.)
  await page.mouse.move(300, 300);
  const first = await snapshot(page);
  await page.waitForTimeout(300);
  expect(await snapshot(page)).not.toBe(first);
  // It stays awake for a while after the last touch: still moving 1.5 s later.
  await page.waitForTimeout(1200);
  const later = await snapshot(page);
  await page.waitForTimeout(300);
  expect(await snapshot(page)).not.toBe(later);
  // Left alone: awake for 2.5 s, then it eases to a stop.
  await expectResting(page);
  const still = await snapshot(page);
  // A pointer wakes it.
  await page.mouse.move(900, 500);
  await expect.poll(() => snapshot(page)).not.toBe(still);
});

test('while a reply is being written the sphere keeps moving, and it rests once the reply is stopped', async ({
  page,
}) => {
  test.setTimeout(120_000);
  await page.addInitScript(() => {
    localStorage.setItem('my_ai_selected_model', 'Gemma4-26B-A4B-it-GGUF');
    localStorage.setItem('my_ai_selected_model_name', 'Gemma4-26B-A4B-it-GGUF');
    // The sphere's ripple and pulse fade frame by frame: with blurred panels over it a software-drawn
    // page runs at about 25 frames a second and they take twice as long. Solid panels keep it at 60.
    localStorage.setItem('my_ai_glass_mode', 'solid');
  });
  // The reply never arrives: the turn stays open until Stop.
  await page.route('**/v1/chat/completions', () => new Promise<void>(() => undefined));
  await page.goto('/');
  await page.getByLabel('Message', { exact: true }).fill('Say hello');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('status').filter({ hasText: 'Thinking' })).toBeVisible();
  // The send's own ripple runs for about 8 s and the awake time is 2.5 s: after 14 s only the pulse
  // can still be keeping the sphere moving.
  await page.waitForTimeout(14_000);
  const during = await snapshot(page);
  await page.waitForTimeout(400);
  expect(await snapshot(page)).not.toBe(during);
  // Stop ends the turn: the pulse stops and the sphere comes to rest.
  await page.getByRole('button', { name: 'Stop the reply' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Ready' })).toBeVisible();
  await expectResting(page, 30_000);
});

for (const mode of ['light', 'dark'] as const) {
  for (const route of ['/', '/chat/theme1']) {
    test(`${mode} theme on ${route}: body is transparent and the sphere is drawn`, async ({
      page,
    }) => {
      await setTheme(page, mode);
      await page.route(/\/api\/chats\/theme1$/, (r) =>
        r.fulfill({ json: { id: 'theme1', title: 't', is_running: false, messages: [] } }),
      );
      await page.goto(route);
      await expect(page.locator('.sphere__dots')).toHaveCount(1);
      expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe(
        'rgba(0, 0, 0, 0)',
      );
      // The canvas has painted something visible (a dot), not just an empty surface.
      await expect.poll(() => canvasHasPixels(page)).toBe(true);
    });
  }

  test(`${mode} theme: the logs page keeps the sphere, dimmed, on an opaque page background`, async ({
    page,
  }) => {
    await setTheme(page, mode);
    await page.goto('/logs');
    await expect(page.locator('.sphere__dots')).toHaveCount(1);
    const dim = await page.evaluate(() => document.documentElement.dataset.dim);
    expect(dim).toBe('read');
    const html = await page.evaluate(
      () => getComputedStyle(document.documentElement).backgroundColor,
    );
    expect(html).not.toBe('rgba(0, 0, 0, 0)');
  });
}
