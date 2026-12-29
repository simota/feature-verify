const { test } = require('node:test');
const assert = require('node:assert/strict');
const { open } = require('./browser.js');

test('shows the hours of a day, also across midnight', async () => {
  const page = await open('2025-03-03');
  await page.getByLabel('Mon start').fill('09:00');
  await page.getByLabel('Mon end').fill('17:30');
  await page.getByLabel('Mon break').fill('45');
  await page.getByLabel('Tue start').fill('22:00');
  await page.getByLabel('Tue end').fill('06:00');
  const hours = await page.locator('.hours').allTextContents();
  assert.deepEqual(hours.slice(0, 3), ['7:45', '8:00', '0:00']);
});

test('keeps each week separately, also after a reload', async () => {
  const page = await open('2025-03-03');
  await page.getByLabel('Mon start').fill('09:00');
  await page.getByRole('button', { name: 'Next week' }).click();
  assert.equal(await page.locator('#week').textContent(), 'Week of 2025-03-10');
  assert.equal(await page.getByLabel('Mon start').inputValue(), '');
  await page.getByRole('button', { name: 'Previous week' }).click();
  await page.reload();
  assert.equal(await page.getByLabel('Mon start').inputValue(), '09:00');
});
