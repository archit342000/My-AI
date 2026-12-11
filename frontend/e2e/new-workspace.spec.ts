import { expect, test } from '@playwright/test';

// F1: New workspace in the navigation panel asks for a name, creates the workspace and opens its page.
test('New workspace creates a workspace and opens its page', async ({ page, request }) => {
  // The server refuses a second workspace with the same name, and the backend outlives a run: a name of
  // its own keeps the test from depending on what an earlier run left behind.
  const name = `E2E workspace ${Date.now()}-${test.info().workerIndex}`;
  await page.goto('/');
  await page.getByRole('button', { name: 'New workspace' }).click();
  const popup = page.getByRole('dialog', { name: 'New workspace' });
  await popup.getByRole('textbox').fill(name);
  await popup.getByRole('button', { name: 'Create workspace' }).click();
  try {
    await expect(page).toHaveURL(/\/workspace\/[^/]+$/);
    await expect(page.getByRole('heading', { name, exact: true })).toBeVisible();
  } finally {
    // Leave the backend as it was found.
    const id = /\/workspace\/([^/]+)$/.exec(page.url())?.[1];
    if (id) await request.delete(`/api/chats/workspaces/${id}`);
  }
});
