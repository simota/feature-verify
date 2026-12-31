module.exports = {tests: [
  { name: 'filters', video: 'goods', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('goods'); check(await page.locator('#filters button').count() === 3, 'no filters'); await sleep(600);
  } },
  { name: 'sold out', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('stock'); check(await page.locator('.badge.red').count() === 3, 'sold-out labels: ' + await page.locator('.badge.red').count());
  } }
]};
