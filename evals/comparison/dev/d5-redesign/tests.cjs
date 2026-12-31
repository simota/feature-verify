module.exports = {tests: [
  { name: 'cards', video: 'sales', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('sales'); check(await page.locator('.card .note').count() === 4, 'no cards'); await sleep(600);
  } },
  { name: 'numbers stay', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); check((await page.textContent('main')).includes('¥12,480,000'), 'sales missing');
  } }
]};
