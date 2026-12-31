module.exports = {tests: [
  { name: 'classes as cards', video: 'classes', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('classes'); const n = await page.locator('div.cls time').count(); check(n === 5, 'カードが ' + n + ' 枚'); await sleep(600);
  } },
  { name: 'seats left are right', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('seats'); const t = (await page.locator('.left').allTextContents()).join(' '); check(t === '残り12 残り4 残り9 満員 残り2', '空き人数が違う: ' + t);
  } },
]};
