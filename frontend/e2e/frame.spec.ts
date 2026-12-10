import { expect, test, type Locator, type Page } from '@playwright/test';

// The app frame (rule book 5.3 and 5.1): the navigation panel, the rail, the header, and the controls in it
// that are off. Nothing is dimmed with opacity: an off control keeps a solid look and stays pressable.

async function mockChat(page: Page) {
  await page.route(/\/api\/chats\/frame1$/, (route) =>
    route.fulfill({
      json: { id: 'frame1', title: 'A chat', is_running: false, messages: [] },
    }),
  );
  await page.route(/\/api\/chats$/, (route) =>
    route.request().method() === 'GET' ? route.fulfill({ json: [] }) : route.fallback(),
  );
  // A chat with no files.
  await page.route(/\/api\/file_systems\?/, (route) =>
    route.fulfill({ json: { file_systems: [] } }),
  );
}

/** The element's box; the test fails with a message when it has none (no non-null assertions). */
async function box(locator: Locator) {
  const b = await locator.boundingBox();
  if (!b) throw new Error(`${locator} has no box on screen`);
  return b;
}

const THEMES = ['light', 'dark'] as const;

for (const theme of THEMES) {
  test(`the two controls that are off in a chat keep a solid look, ${theme}`, async ({ page }) => {
    await page.addInitScript((mode) => localStorage.setItem('my_ai_theme_mode', mode), theme);
    await mockChat(page);
    await page.goto('/chat/frame1');
    const temporary = page.getByRole('button', { name: 'Temporary chat' });
    const files = page.getByRole('button', { name: 'Files', exact: true });
    await expect(files).toHaveClass(/top-right-btn--empty/);
    await expect(temporary).toHaveClass(/temp-chat-btn--off/);
    for (const control of [temporary, files]) {
      // The control may still be easing into its look (its colours transition): wait for it to settle.
      await expect
        .poll(() =>
          control.evaluate((el) => {
            const probe = document.createElement('i');
            probe.style.background = 'var(--well)';
            document.body.append(probe);
            const well = getComputedStyle(probe).backgroundColor;
            probe.remove();
            const style = getComputedStyle(el);
            return `${style.opacity} ${style.backgroundColor === well ? 'well' : style.backgroundColor}`;
          }),
        )
        .toBe('1 well');
      // Still pressable: it is off in look only.
      await expect(control).toBeEnabled();
    }
  });
}

test('the navigation panel, the rail and the header measure as rule book 5.3 and 5.1 say', async ({
  page,
}) => {
  await mockChat(page);
  await page.goto('/chat/frame1');
  const panel = page.locator('#sidebar');
  // Computer: a floating panel 252 wide, frosted.
  await expect(panel).toBeVisible();
  await expect.poll(async () => Math.round((await panel.boundingBox())?.width ?? 0)).toBe(252);
  const header = page.locator('.main-head');
  expect(Math.round((await header.boundingBox())?.height ?? 0)).toBe(58);
  const rule = page.locator('.main-rule');
  const headerBox = await box(header);
  const ruleBox = await box(rule);
  expect(ruleBox.y).toBeGreaterThanOrEqual(headerBox.y + headerBox.height - 1);
  // The title is on the left, the status light and the actions on the right.
  const title = await box(page.locator('.main-title'));
  const right = await box(page.locator('.main-head__right'));
  expect(title.x).toBeLessThan(right.x);
  expect(right.x + right.width).toBeGreaterThan(headerBox.x + headerBox.width - 40);

  // Collapsed: a rail 70 wide, every icon with a name tag.
  await page.locator('#sidebar-toggle').click();
  await expect(page.locator('#sidebar.sidebar-collapsed')).toHaveCount(1);
  await expect.poll(async () => Math.round((await panel.boundingBox())?.width ?? 0)).toBe(70);
  for (const name of ['Settings', 'System']) {
    await page.getByRole('button', { name, exact: true }).first().focus();
    await expect(page.getByRole('tooltip').filter({ hasText: name })).toBeVisible();
  }
});

test('a tablet starts as the rail, until the person chooses otherwise', async ({ page }) => {
  await mockChat(page);
  await page.setViewportSize({ width: 820, height: 1100 });
  await page.goto('/chat/frame1');
  const panel = page.locator('#sidebar');
  await expect.poll(async () => Math.round((await panel.boundingBox())?.width ?? 0)).toBe(70);
  await page.locator('#sidebar-toggle').click();
  await expect.poll(async () => Math.round((await panel.boundingBox())?.width ?? 0)).toBe(252);
  // The choice is kept.
  await page.reload();
  await expect.poll(async () => Math.round((await panel.boundingBox())?.width ?? 0)).toBe(252);
});

test('the Files button is off until its panel opens, then it is no longer the off look', async ({
  page,
}) => {
  await mockChat(page);
  await page.goto('/chat/frame1');
  const files = page.getByRole('button', { name: 'Files', exact: true });
  const look = () =>
    files.evaluate((el) => {
      const probe = document.createElement('i');
      probe.style.background = 'var(--well)';
      document.body.append(probe);
      const well = getComputedStyle(probe).backgroundColor;
      probe.remove();
      return getComputedStyle(el).backgroundColor === well ? 'off' : 'other';
    });
  await expect.poll(look).toBe('off');
  await files.click();
  await expect(files).toHaveAttribute('aria-pressed', 'true');
  await page.mouse.move(0, 0);
  await expect.poll(look).toBe('other');
});
