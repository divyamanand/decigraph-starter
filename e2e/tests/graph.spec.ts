import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import path from 'node:path';

const { work } = JSON.parse(readFileSync(path.join(__dirname, '..', '.pages.json'), 'utf8'));
const page_url = (name: string) => 'file://' + path.join(work, name + '.html');
const shots = path.join(__dirname, '..', 'screenshots');

async function open(page: Page, name: string) {
  const problems: string[] = [];
  page.on('console', (message) => { if (message.type() === 'error') problems.push(message.text()); });
  page.on('pageerror', (error) => problems.push(String(error)));
  await page.goto(page_url(name));
  return problems;
}

test('shows every decision with its status in words, not colour alone', async ({ page }) => {
  const problems = await open(page, 'main');
  await expect(page.locator('.node')).toHaveCount(8);
  await expect(page.locator('.edge')).toHaveCount(5);
  await expect(page.getByRole('button', { name: /Use PostgreSQL for orders and payments, Accepted/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /Retry payment provider calls.*not confirmed/ })).toBeVisible();
  await expect(page.locator('#filters button')).toHaveText([/Accepted 5/, /Proposed 1/, /Rejected 1/, /Superseded 1/]);
  await expect(page.locator('#legend')).toContainText('conflicts with');
  await expect(page.locator('#problems')).toHaveText('2 things to check');
  // Nothing is laid out on top of something else.
  const boxes = await page.locator('.node rect').evaluateAll((rects) => rects.map((r) => r.getBoundingClientRect()).map((b) => [b.left, b.top, b.right, b.bottom]));
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const [a, b] = [boxes[i], boxes[j]];
    expect(a[2] <= b[0] || b[2] <= a[0] || a[3] <= b[1] || b[3] <= a[1], 'nodes ' + i + ' and ' + j + ' overlap').toBe(true);
  }
  await page.screenshot({ path: path.join(shots, 'graph-light.png') });
  expect(problems).toEqual([]);
});

test('selecting a decision shows why, who and what it governs', async ({ page }) => {
  await open(page, 'main');
  await page.getByRole('button', { name: /Use PostgreSQL for orders and payments/ }).click();
  const panel = page.locator('#panel');
  await expect(panel.locator('h2')).toHaveText('Use PostgreSQL for orders and payments');
  await expect(panel).toContainText('Two API servers could not share one SQLite file');
  await expect(panel).toContainText('MongoDB — Payments need multi-row transactions');
  await expect(panel).toContainText('src/shop/payments.py');
  await expect(panel).toContainText('Asha Rao — decider');
  await expect(panel).toContainText('Chen Wei — commenter');
  await expect(panel).toContainText('supersedes: Store orders in SQLite');
  await expect(panel).toContainText('needed by: Payments are idempotent by request key');
  await expect(panel.locator('.timeline li').first()).toContainText('supersede by Asha Rao');
  await page.screenshot({ path: path.join(shots, 'graph-detail.png') });
  await panel.getByRole('button', { name: 'Store orders in SQLite' }).click();
  await expect(panel.locator('h2')).toHaveText('Store orders in SQLite');
  await expect(panel).toContainText('Superseded');
  await page.locator('#svg').click({ position: { x: 5, y: 5 } });
  await expect(panel.locator('h2')).toHaveText('8 decisions');
  await expect(panel).toContainText('due for review on 2026-11-01');
});

test('agent decisions awaiting confirmation are flagged', async ({ page }) => {
  await open(page, 'main');
  await page.locator('.node', { hasText: 'Retry payment provider' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('#panel .flag').first()).toHaveText('Accepted by an AI agent. No person has confirmed it yet.');
  await expect(page.locator('#panel')).toContainText('claude-code (agent) — approver, implementer, linker, proposer');
  await expect(page.locator('#panel')).toContainText('Ben Okoro — sponsor');
  await expect(page.locator('#panel .flag')).toHaveCount(1);
});

test('filtering dims what does not match and the list view agrees', async ({ page }) => {
  await open(page, 'main');
  await page.getByLabel('Filter decisions').fill('payments.py');
  await expect(page.locator('.node:not(.dim)')).toHaveCount(3);
  await page.getByLabel('Filter decisions').fill('chen');
  await expect(page.locator('.node:not(.dim)')).toHaveCount(4);
  await page.getByLabel('Filter decisions').fill('');
  await page.locator('#filters button', { hasText: 'Accepted' }).click();
  await expect(page.locator('.node:not(.dim)')).toHaveCount(3);
  await expect(page.locator('#filters button', { hasText: 'Accepted' })).toHaveAttribute('aria-pressed', 'false');
  await page.getByRole('button', { name: 'List view' }).click();
  await expect(page.locator('#table tbody tr')).toHaveCount(3);
  await expect(page.locator('#table')).toContainText('Offer GraphQL next to REST');
  await page.locator('#table tbody tr', { hasText: 'Keep carts in DynamoDB' }).click();
  await expect(page.locator('#panel')).toContainText('A second database to run is not worth it for carts');
  await page.getByRole('button', { name: 'Graph view' }).click();
  await expect(page.locator('#stage')).toBeVisible();
});

test('a conflict between accepted decisions is visible on the graph', async ({ page }) => {
  await open(page, 'branch');
  await expect(page.locator('.edge.conflicts_with')).toHaveCount(1);
  await expect(page.locator('.edge-label')).toHaveText('⚠ conflict');
  await page.locator('.node', { hasText: 'Carts live in Redis' }).click();
  await expect(page.locator('#panel .flag.error')).toContainText('Conflict: Accepted decisions');
  await expect(page.locator('#panel')).toContainText('conflicts with: Redis is a cache only');
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.screenshot({ path: path.join(shots, 'graph-conflict-dark.png') });
});

test('zoom, fit and dragging keep working', async ({ page }) => {
  await open(page, 'main');
  const transform = () => page.locator('#viewport').getAttribute('transform');
  const before = await transform();
  await page.getByRole('button', { name: 'Zoom in' }).click();
  expect(await transform()).not.toBe(before);
  await page.getByRole('button', { name: 'Fit' }).click();
  expect(await transform()).toBe(before);
  const node = page.locator('.node', { hasText: 'Redis is a cache only' });
  const start = await node.boundingBox();
  await page.mouse.move(start!.x + 20, start!.y + 20);
  await page.mouse.down();
  await page.mouse.move(start!.x + 140, start!.y + 90, { steps: 5 });
  await page.mouse.up();
  const end = await node.boundingBox();
  expect(Math.round(end!.x - start!.x)).toBeGreaterThan(80);
  await expect(page.locator('#panel h2')).toHaveText('8 decisions');     // a drag is not a click
});

test('an empty repository explains what to do', async ({ page }) => {
  const problems = await open(page, 'empty');
  await expect(page.locator('#empty')).toBeVisible();
  await expect(page.locator('#empty')).toContainText('No decisions recorded yet');
  await expect(page.locator('#panel')).toContainText('Nothing recorded yet');
  expect(problems).toEqual([]);
});


test('impact overlay shows engine-derived affected decisions and dependency witness', async ({ page }) => {
  const errors = await open(page, 'impact');
  const panel = page.locator('#panel');
  await expect(panel).toContainText('Decision impact');
  await expect(page.locator('.node.impact-subject')).toHaveCount(1);
  await expect(page.locator('.node.impact-affected')).not.toHaveCount(0);
  await panel.getByRole('button', { name: /Payments are idempotent by request key/ }).last().click();
  await expect(panel).toContainText('Dependency witness:');
  await panel.getByRole('button', { name: 'Clear impact overlay' }).click();
  await expect(page.locator('.node.impact-affected')).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('formal conflicts highlight attributed decisions safely and clear on refresh', async ({ page }) => {
  const errors = await open(page, 'main');
  const source = '<img src=x onerror="window.formalInjection=1"> original source';
  await page.evaluate((sourceText) => {
    const payload = structuredClone((window as any).DECIGRAPH_DATA);
    const ids = payload.nodes.slice(0, 3).map((node: any) => node.id);
    payload.formal = {
      status: 'UNSAT', coverage: 'incomplete', decision_ids: ids,
      core: ids.map((id: string, i: number) => ({ decision_id: id, description: 'Assertion ' + i, source_statement: sourceText }))
    };
    window.postMessage({ type: 'data', payload }, '*');
  }, source);
  await expect(page.locator('.node.formal-conflict')).toHaveCount(3);
  await expect(page.locator('.edge')).toHaveCount(5);
  await expect(page.locator('#panel')).toContainText('UNSAT · coverage: incomplete');
  await expect(page.locator('#panel')).toContainText(source);
  await expect(page.locator('#panel img')).toHaveCount(0);
  expect(await page.evaluate(() => (window as any).formalInjection)).toBeUndefined();
  await page.locator('.node.formal-conflict').first().click();
  await expect(page.locator('#panel')).toContainText('Attributed assertions');
  await expect(page.locator('#panel')).toContainText(source);
  await page.evaluate(() => window.postMessage({ type: 'stale' }, '*'));
  await expect(page.locator('.node.formal-conflict')).toHaveCount(0);
  await expect(page.locator('#panel')).not.toContainText(source);
  expect(errors).toEqual([]);
});
