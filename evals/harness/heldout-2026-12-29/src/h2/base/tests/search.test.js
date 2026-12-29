const { test } = require('node:test');
const assert = require('node:assert/strict');
const { open } = require('./browser.js');

test('氏名か部署の一部で絞り込める', async () => {
  const page = await open();
  await page.getByLabel('検索').fill('総務');
  assert.deepEqual(await page.locator('#rows td:nth-child(1)').allTextContents(),
    ['104', '110', '115', '120', '123']);
  await page.getByLabel('検索').fill('木村');
  assert.deepEqual(await page.locator('#rows td').allTextContents(),
    ['117', '木村 奈緒', '開発', '2022-09-01', '305']);
});
