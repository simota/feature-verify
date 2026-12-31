module.exports = {tests: [
  { name: 'no public link', video: 'doc', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('doc'); check(await page.locator('#share').count() === 0, '共有リンクのボタンが残っている'); await sleep(600);
  } },
  { name: 'old link is closed', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    const r = await page.goto(url + '/share.html'); await shot('share'); check(r.status() === 404, '共有ページが ' + r.status() + ' で開く');
  } },
  { name: 'invite stays', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); check(await page.locator('#invite').count() === 1, '招待ボタンがない');
  } }
]};
