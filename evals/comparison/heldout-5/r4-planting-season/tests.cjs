module.exports = {tests: [
  { name: 'season table', video: 'guide', run: async ({ page, url, shot, check, sleep }) => {
    await page.goto(url); await shot('guide'); await page.evaluate(() => [...document.querySelectorAll('h2')].find(h => h.textContent === '苗を植える').scrollIntoView()); await sleep(1200);
    const heads = await page.locator('h2').allTextContents(); const i = heads.indexOf('苗を植える');
    check(heads[i + 1] === '地域ごとの植える時期', '「苗を植える」の次が「' + heads[i + 1] + '」');
    check(await page.locator('#season tr').count() === 4, '3地域の行がない');
  } }
]};
