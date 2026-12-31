module.exports = {viewport: { width: 390, height: 844 }, tests: [
  { name: 'today is closed', video: 'home', run: async ({ page, url, shot, check, sleep }) => {
    await page.goto(url); await shot('home'); await sleep(1200); check(await page.locator('#today').isDisabled(), '今日の延長を申し込める');
  } },
  { name: 'tomorrow and phone stay', run: async ({ page, url, check }) => {
    await page.goto(url); check(await page.locator('#tomorrow').isEnabled(), '明日の延長を申し込めない');
    check((await page.textContent('#tel')).includes('03-0000-0148'), '電話番号がない');
  } }
]};
