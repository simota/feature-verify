const { test } = require('node:test');
const assert = require('node:assert/strict');
const { open } = require('./browser.js');

const button = (page, name) => page.getByRole('button', { name });
const texts = (page, selector) => page.locator(selector).allTextContents();

async function fill(page, day, start, end, pause) {
  if (start) await page.getByLabel(`${day} start`).fill(start);
  if (end) await page.getByLabel(`${day} end`).fill(end);
  if (pause) await page.getByLabel(`${day} break`).fill(pause);
}

async function entries(page, day) {
  return Promise.all(['start', 'end', 'break'].map(
    (field) => page.getByLabel(`${day} ${field}`).inputValue()));
}

test('daily hours are rounded to the nearest quarter hour', async () => {
  const page = await open('2025-03-03');
  await fill(page, 'Mon', '09:00', '17:07');
  await fill(page, 'Tue', '09:00', '17:08');
  await fill(page, 'Wed', '09:00', '17:52', '30');
  await fill(page, 'Thu', '09:00', '17:53', '30');
  await fill(page, 'Fri', '22:00', '06:01');
  assert.deepEqual(await texts(page, '.hours'),
    ['8:00', '8:15', '8:15', '8:30', '8:00', '0:00', '0:00']);
});

test('the week total adds up the daily hours', async () => {
  const page = await open('2025-03-03');
  assert.equal(await page.locator('#total').textContent(), '0:00');
  await fill(page, 'Mon', '09:00', '17:30', '30');
  await fill(page, 'Tue', '08:15', '16:00');
  await fill(page, 'Sat', '10:00', '12:30');
  assert.deepEqual(await texts(page, '.hours'),
    ['8:00', '7:45', '0:00', '0:00', '0:00', '2:30', '0:00']);
  assert.equal(await page.locator('#total').textContent(), '18:15');
});

test('long days are noted next to their hours', async () => {
  const page = await open('2025-03-03');
  await fill(page, 'Mon', '08:00', '17:00', '30');
  await fill(page, 'Tue', '08:00', '19:30', '30');
  assert.equal(await page.getByRole('columnheader', { name: 'Note' }).count(), 1);
  assert.equal(await page.locator('.note').count(), 7);
  assert.deepEqual((await texts(page, '.hours')).slice(0, 2), ['8:30', '11:00']);
});

test('last week is copied into empty days only', async () => {
  const page = await open('2025-03-03');
  await fill(page, 'Mon', '09:00', '17:00', '30');
  await fill(page, 'Tue', '09:15', '17:15', '45');
  await fill(page, 'Wed', '09:30', '17:30', '60');
  await fill(page, 'Thu', '10:00', '18:00', '15');
  await button(page, 'Next week').click();
  await fill(page, 'Tue', '13:00', '15:00', '5');
  await fill(page, 'Wed', '07:00');
  await fill(page, 'Thu', '', '20:00');
  await fill(page, 'Fri', '', '', '20');
  await button(page, 'Copy last week').click();
  for (const reload of [false, true]) {
    if (reload) await page.reload();
    assert.deepEqual(await entries(page, 'Mon'), ['09:00', '17:00', '30']);
    assert.deepEqual(await entries(page, 'Tue'), ['13:00', '15:00', '5']);
    assert.deepEqual(await entries(page, 'Wed'), ['07:00', '', '']);
    assert.deepEqual(await entries(page, 'Thu'), ['', '20:00', '']);
    assert.deepEqual(await entries(page, 'Fri'), ['', '', '20']);
  }
  await button(page, 'Previous week').click();
  assert.deepEqual(await entries(page, 'Tue'), ['09:15', '17:15', '45']);
});

test('a submitted week is read-only', async () => {
  const page = await open('2025-03-03');
  await fill(page, 'Mon', '09:00', '17:00');
  await button(page, 'Submit week').click();
  for (const input of await page.locator('#days input').all()) {
    assert.equal(await input.isEditable(), false);
  }
  await page.reload();
  assert.equal(await page.getByRole('status').textContent(), 'Submitted');
  assert.equal(await button(page, 'Submit week').isEnabled(), false);
  assert.deepEqual(await entries(page, 'Mon'), ['09:00', '17:00', '']);
  await button(page, 'Next week').click();
  assert.equal(await page.getByRole('status').textContent(), '');
  assert.equal(await page.getByLabel('Mon start').isEditable(), true);
});
