module.exports = {tests: [
  { name: 'year end section', video: 'guide', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('guide'); await page.locator('section').nth(3).scrollIntoViewIfNeeded(); await sleep(900); const h = await page.locator('section h2').allTextContents(); check(h[h.indexOf('手数料') + 1] === '年末年始の収集', '手数料の次は ' + h[h.indexOf('手数料') + 1]);
  } },
]};
