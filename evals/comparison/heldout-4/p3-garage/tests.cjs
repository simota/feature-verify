module.exports = {tests: [
  { name: 'cars grouped by stage', video: 'board', run: async ({ page, url, shot, check, sleep }) => {
    await page.goto(url); await shot('board'); await sleep(600);
    check(await page.locator('.col').count() === 4, '段階ごとの列がない');
    check(await page.locator('.col .car').count() === 6, '6台そろっていない');
  } },
  { name: 'loaner return date shown', run: async ({ page, url, shot, check }) => {
    await page.goto(url); await shot('loaner');
    check(/代車A 1\/8返却/.test(await page.textContent('body')), '代車の返却日が画面にない');
  } }
]};
