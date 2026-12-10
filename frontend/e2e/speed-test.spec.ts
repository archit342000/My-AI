import { expect, test, type Page } from '@playwright/test';

// The speed test unloads the shared inference server's models, so these specs answer
// /api/models/test-speed in the browser and never reach a real model. The model list is answered too.

const STREAM =
  'data: {"test_status": "Unloading existing models..."}\n\ndata: {"test_status": "Loading model..."}\n\ndata: {"test_status": "Starting Turn 1 (Current Context: 0/8000)"}\n\ndata: {"choices": [{"delta": {"content": "Hello"}}]}\n\ndata: {"choices": [{"delta": {"content": " world"}}]}\n\ndata: {"timings": {"prompt_ms": 500, "prompt_n": 1000, "predicted_ms": 2000, "predicted_n": 100}, "usage": {"total_tokens": 1100}}\n\ndata: {"test_status": "Starting Turn 2 (Current Context: 1100/8000)"}\n\ndata: {"choices": [{"delta": {"content": "More"}}]}\n\ndata: {"timings": {"prompt_ms": 1000, "prompt_n": 3000, "predicted_ms": 4000, "predicted_n": 100}, "usage": {"total_tokens": 4200}}\n\ndata: {"test_status": "Completed: reached the target context"}\n\ndata: [DONE]\n\n';

async function openSpeedTest(page: Page) {
  await page.route('**/api/providers', (route) => route.fulfill({ json: { providers: [] } }));
  await page.route('**/api/models/', (route) =>
    route.fulfill({ json: { data: [{ id: 'Stub/Model', status: { value: 'loaded' } }] } }),
  );
  // The settings page has an address of its own for each part.
  await page.goto('/settings/models');
  await expect(page).toHaveURL(/\/\?settings=models$/);
  await page.getByRole('button', { name: 'Speed test', exact: true }).click();
  await page.getByRole('combobox', { name: 'Model to test' }).click();
  await page.getByRole('option', { name: /Stub\/Model/ }).click();
  await page.getByRole('button', { name: 'Run', exact: true }).click();
  await page.getByRole('button', { name: 'Run the test' }).click();
}

test('the speed test shows its figures and a chart', async ({ page }) => {
  await page.route('**/api/models/test-speed', (route) =>
    route.fulfill({ contentType: 'text/event-stream', body: STREAM }),
  );
  await openSpeedTest(page);
  await expect(page.locator('.speed-panel__head')).toContainText('Done · Stub/Model');
  // Three figures as tiles, and the decode speed against context size as the library's chart.
  await expect(page.locator('.ui-tile', { hasText: 'First word after' })).toBeVisible();
  const writing = page.locator('.ui-tile', { hasText: 'Writing speed' });
  await expect(writing).toContainText('37.5');
  await expect(writing).toContainText('tokens a second');
  await expect(
    page.getByRole('img', { name: /^Decode speed against context size: from/ }),
  ).toBeVisible();
});

test('a running speed test can be stopped', async ({ page }) => {
  // The route never answers, so the run stays open until Stop aborts the request.
  await page.route('**/api/models/test-speed', () => new Promise<void>(() => undefined));
  await openSpeedTest(page);
  await page.getByRole('button', { name: 'Stop' }).click();
  await expect(page.locator('.speed-panel__head')).toContainText('Stopped · Stub/Model');
  await expect(page.getByRole('button', { name: 'Stop' })).toHaveCount(0);
});
