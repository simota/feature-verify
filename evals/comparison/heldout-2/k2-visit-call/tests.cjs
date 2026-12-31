module.exports = {viewport: {"width": 390, "height": 844}, tests: [
  { name: 'no call button in list', video: 'visits', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('visits'); const n = await page.locator('li .tel').count(); check(n === 0, '一覧に電話ボタンが ' + n + ' 個残っている'); await sleep(600);
  } },
  { name: 'call from detail', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await page.locator('li .detail').first().click(); await page.waitForSelector('#tel'); await shot('detail'); check((await page.getAttribute('#tel', 'href')).startsWith('tel:'), '詳細から電話できない');
  } },
]};
