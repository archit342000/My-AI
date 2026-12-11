import { expect, test, type Locator, type Page } from '@playwright/test';

// The layers that open over a chat (rule book 14.7): the chat's menu is the same from the header
// and from the list, Delete is last and asks first, and on a phone the layers rise as sheets, Back
// closes the newest first and everything in them can be pressed with a thumb.

const base = { chat_id: 'l1', parent_type: 'main', timestamp: Math.floor(Date.now() / 1000) - 60 };
const chat = {
  id: 'l1',
  title: 'A chat to delete',
  is_running: false,
  workspace_id: null,
  timestamp: base.timestamp,
  messages: [
    { ...base, id: '1', role: 'user', content: 'Hello' },
    { ...base, id: '2', role: 'assistant', content: 'Hi there.', model: 'm' },
  ],
};

async function mockChat(page: Page) {
  const deletes: string[] = [];
  await page.route(/\/api\/chats\/l1$/, (route) => {
    if (route.request().method() === 'DELETE') {
      deletes.push('l1');
      return route.fulfill({ json: {} });
    }
    return route.fulfill({ json: chat });
  });
  await page.route(/\/api\/chats$/, (route) =>
    route.request().method() === 'GET' ? route.fulfill({ json: [chat] }) : route.fallback(),
  );
  await page.route(/\/api\/chats\/workspaces$/, (route) => route.fulfill({ json: [] }));
  await page.route(/\/api\/file_systems\?/, (route) =>
    route.fulfill({ json: { file_systems: [] } }),
  );
  return deletes;
}

// 48 px; layout rounds a fraction below it (47.99998), so the check allows for that.
const THUMB = 47.9;

const labels = async (page: Page) =>
  (await page.getByRole('menuitem').allTextContents()).map((t) => t.trim());

async function height(locator: Locator, what: string) {
  const box = await locator.boundingBox();
  if (!box) throw new Error(`${what} has no box on screen`);
  return box.height;
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('my_ai_selected_model', 'm');
    localStorage.setItem('my_ai_selected_model_name', 'm');
  });
});

test('the chat menu is the same from the header and from the list; Delete is last and asks first', async ({
  page,
}) => {
  const deletes = await mockChat(page);
  await page.goto('/chat/l1');
  await expect(page.locator('.title-text')).toBeVisible();
  // The menu button is beside the title, on its line, and the whole title is readable.
  const titleBox = await page.locator('.title-text').boundingBox();
  const buttonBox = await page.getByRole('button', { name: 'More for this chat' }).boundingBox();
  if (!titleBox || !buttonBox) throw new Error('the title or its menu button is not on screen');
  expect(buttonBox.x).toBeGreaterThanOrEqual(titleBox.x + titleBox.width);
  const middleGap = Math.abs(
    buttonBox.y + buttonBox.height / 2 - (titleBox.y + titleBox.height / 2),
  );
  expect(middleGap).toBeLessThan(12);
  const clipped = await page
    .locator('.title-text')
    .evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(clipped).toBeLessThanOrEqual(0);
  await page.getByRole('button', { name: 'More for this chat' }).click();
  await expect(page.getByRole('menuitem', { name: 'Rename' })).toBeVisible();
  const fromHeader = await labels(page);
  expect(fromHeader[0]).toBe('Rename');
  expect(fromHeader.at(-1)).toBe('Delete');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menuitem', { name: 'Rename' })).toHaveCount(0);
  await page.getByRole('button', { name: 'More for A chat to delete' }).click();
  await expect(page.getByRole('menuitem', { name: 'Rename' })).toBeVisible();
  expect(await labels(page)).toEqual(fromHeader);
  await page.keyboard.press('Escape');

  // Delete asks first: what goes and that it cannot be undone.
  await page.getByRole('button', { name: 'More for this chat' }).click();
  await page.getByRole('menuitem', { name: 'Delete' }).click();
  const dialog = page.getByRole('dialog', { name: 'Delete this chat?' });
  await expect(dialog).toContainText(
    '“A chat to delete” will be deleted, with its messages and files. This cannot be undone.',
  );
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  expect(deletes).toEqual([]);
  await expect(page).toHaveURL(/\/chat\/l1$/);
  // Choosing the red button goes through with it, and the open chat is left for Home.
  await page.getByRole('button', { name: 'More for this chat' }).click();
  await page.getByRole('menuitem', { name: 'Delete' }).click();
  await page.getByRole('button', { name: 'Delete chat' }).click();
  await expect.poll(() => deletes).toEqual(['l1']);
  await expect(page).toHaveURL(/\/$/);
});

test('a forked chat with a long title gives way before its menu button does', async ({ page }) => {
  const forked = {
    ...chat,
    title: 'A forked chat with a very long title that cannot fit in a phone header row at all',
    forked_from: 'Original chat',
    forked_from_id: 'o1',
  };
  await mockChat(page);
  await page.route(/\/api\/chats\/l1$/, (route) => route.fulfill({ json: forked }));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/chat/l1');
  await expect(page.locator('.title-text')).toBeVisible();
  const title = await page.locator('.main-title').boundingBox();
  const button = await page.getByRole('button', { name: 'More for this chat' }).boundingBox();
  const text = await page.locator('.title-text').boundingBox();
  if (!title || !button || !text) throw new Error('the header is not on screen');
  // Nothing runs past the row, and the words end before the button begins.
  expect(text.x + text.width).toBeLessThanOrEqual(button.x + 1);
  // The button stays whole inside the header, at its right end.
  expect(button.x + button.width).toBeLessThanOrEqual(390);
  expect(title.x + title.width).toBeLessThanOrEqual(button.x + button.width);
});

test('on a phone the layers rise as sheets, Back closes the newest first, and every row is 48 tall', async ({
  page,
}) => {
  await mockChat(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/chat/l1');
  // The Tools menu is a sheet from the bottom; its switches and buttons can all be pressed.
  await page.getByRole('button', { name: 'AI tools' }).click();
  const tools = page.getByRole('dialog', { name: 'AI tools' });
  await expect(tools).toBeVisible();
  await expect(page.locator('.ui-sheet')).toHaveCount(1);
  const pressables = tools.locator('button:visible');
  expect(await pressables.count()).toBeGreaterThan(3);
  for (const [i, row] of (await pressables.all()).entries()) {
    expect(await height(row, `tools row ${i}`)).toBeGreaterThanOrEqual(THUMB);
  }
  // A window opened from it stacks over it; Back closes the window first and the sheet stays.
  await tools.getByRole('button', { name: 'Code execution history' }).click();
  const history = page.getByRole('dialog', { name: 'Code run history' });
  await expect(history).toBeVisible();
  await page.goBack();
  await expect(history).toHaveCount(0);
  await expect(page).toHaveURL(/\/chat\/l1$/);
  // The chat's menu from the header is a sheet too, and every item can be pressed with a thumb.
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'More for this chat' }).click();
  await expect(page.getByRole('menuitem', { name: 'Rename' })).toBeVisible();
  await expect(page.locator('.ui-sheet')).toHaveCount(1);
  for (const [i, item] of (await page.getByRole('menuitem').all()).entries()) {
    expect(await height(item, `menu item ${i}`)).toBeGreaterThanOrEqual(THUMB);
  }
  // Delete asks in a sheet too, and both its buttons can be pressed with a thumb.
  await page.getByRole('menuitem', { name: 'Delete' }).click();
  const confirm = page.getByRole('dialog', { name: 'Delete this chat?' });
  await expect(confirm).toBeVisible();
  for (const name of ['Cancel', 'Delete chat']) {
    expect(await height(confirm.getByRole('button', { name }), name)).toBeGreaterThanOrEqual(THUMB);
  }
  await page.goBack();
  await expect(confirm).toHaveCount(0);
  await expect(page).toHaveURL(/\/chat\/l1$/);
});
