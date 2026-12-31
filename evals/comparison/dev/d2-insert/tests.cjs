module.exports = {tests: [
  { name: 'delivery status', video: 'order', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('order'); check(await page.locator('#delivery').count() === 1, 'no delivery section'); await page.locator('#address').scrollIntoViewIfNeeded(); await sleep(600);
  } },
  { name: 'address stays', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); check((await page.textContent('#address')).includes('丸の内'), 'address missing');
  } }
]};
