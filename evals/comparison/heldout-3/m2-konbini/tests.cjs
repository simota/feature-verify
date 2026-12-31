module.exports = {viewport: {"width": 390, "height": 844}, tests: [
  { name: 'konbini closed', video: 'payment', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('payment'); await sleep(500);
    check(await page.locator('#conv input').isDisabled(), 'コンビニ払いを選べる'); await sleep(600);
  } },
  { name: 'card still works', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await sleep(500); await page.click('.go');
    check((await page.textContent('#main')).includes('更新を受け付けました'), 'カードで更新できない');
  } }
]};
