const { test } = require('node:test');
const assert = require('node:assert/strict');
const { open } = require('./browser.js');

const button = (page, name) => page.getByRole('button', { name });
const search = (page, text) => page.getByLabel('検索').fill(text);

async function view(page) {
  const ids = await page.locator('#rows td:nth-child(1)').allTextContents();
  return { ids: ids.map(Number), range: await page.locator('#range').textContent() };
}

const span = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => from + i);

const JOINED = [110, 105, 118, 112, 102, 114, 108, 121, 120, 101,
  104, 107, 116, 123, 103, 109, 115, 117, 106, 111, 113, 119, 122];
const JOINED_DESC = [119, 122, 113, 106, 111, 117, 103, 109, 115, 101,
  104, 107, 116, 123, 120, 108, 121, 102, 114, 112, 105, 118, 110];

test('10人ずつ表示し、範囲と総件数を示す', async () => {
  const page = await open();
  assert.deepEqual(await view(page), { ids: span(101, 110), range: '1〜10件 / 全23件' });
  await button(page, '次へ').click();
  assert.deepEqual(await view(page), { ids: span(111, 120), range: '11〜20件 / 全23件' });
  await button(page, '次へ').click();
  assert.deepEqual(await view(page), { ids: span(121, 123), range: '21〜23件 / 全23件' });
  await button(page, '前へ').click();
  assert.deepEqual(await view(page), { ids: span(111, 120), range: '11〜20件 / 全23件' });
  await search(page, '総務');
  assert.equal((await view(page)).range, '1〜5件 / 全5件');
});

test('見出しで昇順と降順が入れ替わり、同じ値は社員番号順', async () => {
  const page = await open();
  await search(page, '営業');
  await button(page, '内線').click();
  const ascending = [108, 121, 103, 113, 116, 118, 111, 101, 105, 107];
  assert.deepEqual((await view(page)).ids, ascending);
  await button(page, '内線').click();
  assert.deepEqual((await view(page)).ids, [107, 101, 105, 111, 118, 116, 103, 113, 121, 108]);
  await button(page, '入社日').click();
  assert.deepEqual((await view(page)).ids, [105, 118, 108, 121, 101, 107, 116, 103, 111, 113]);
  await button(page, '入社日').click();
  assert.deepEqual((await view(page)).ids, [113, 111, 103, 101, 107, 116, 108, 121, 105, 118]);
  await button(page, '入社日').click();
  assert.deepEqual((await view(page)).ids, [105, 118, 108, 121, 101, 107, 116, 103, 111, 113]);
  await button(page, '内線').click();
  assert.deepEqual((await view(page)).ids, ascending);
});

test('並べ替えは全員が対象で、操作すると1ページ目に戻る', async () => {
  const page = await open();
  await button(page, '次へ').click();
  await button(page, '入社日').click();
  assert.deepEqual(await view(page), { ids: JOINED.slice(0, 10), range: '1〜10件 / 全23件' });
  await button(page, '次へ').click();
  assert.deepEqual((await view(page)).ids, JOINED.slice(10, 20));
  await button(page, '入社日').click();
  assert.deepEqual((await view(page)).ids, JOINED_DESC.slice(0, 10));
  await button(page, '次へ').click();
  await search(page, ' ');
  assert.deepEqual(await view(page), { ids: JOINED_DESC.slice(0, 10), range: '1〜10件 / 全23件' });
  await search(page, '開発');
  assert.deepEqual((await view(page)).ids, [119, 122, 106, 117, 109, 102, 114, 112]);
});

test('端のページと0件では、進めない向きのボタンを押せない', async () => {
  const page = await open();
  const enabled = async () => [
    await button(page, '前へ').isEnabled(), await button(page, '次へ').isEnabled()];
  assert.deepEqual(await enabled(), [false, true]);
  await button(page, '次へ').click();
  assert.deepEqual(await enabled(), [true, true]);
  await button(page, '次へ').click();
  assert.deepEqual(await enabled(), [true, false]);
  await search(page, '営業');
  assert.equal((await view(page)).range, '1〜10件 / 全10件');
  assert.deepEqual(await enabled(), [false, false]);
  await search(page, '該当なし');
  assert.deepEqual(await view(page), { ids: [], range: '0件' });
  assert.deepEqual(await enabled(), [false, false]);
});

test('再読み込みしても検索・並べ替え・ページが保たれる', async () => {
  const page = await open();
  await search(page, ' ');
  await button(page, '入社日').click();
  await button(page, '入社日').click();
  await button(page, '次へ').click();
  await page.reload();
  assert.deepEqual(await view(page), { ids: JOINED_DESC.slice(10, 20), range: '11〜20件 / 全23件' });
  await search(page, '総務');
  await button(page, '内線').click();
  await page.reload();
  assert.equal(await page.getByLabel('検索').inputValue(), '総務');
  assert.deepEqual((await view(page)).ids, [104, 110, 120, 115, 123]);
  await button(page, '内線').click();
  assert.deepEqual((await view(page)).ids, [115, 123, 120, 104, 110]);
});
