module.exports = {viewport: {"width": 390, "height": 844}, tests: [
  { name: 'mfa card', video: 'account', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('account'); check(await page.locator('#mfa').count() === 1, '2段階認証の欄がない'); await sleep(600);
  } }
]};
