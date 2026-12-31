module.exports = {tests: [
  { name: 'day cards', video: 'weekly', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('weekly'); check((await page.textContent('main')).includes('今週の合計 238件'), 'カードがない'); await sleep(600);
  } },
  { name: 'csv stays', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('csv'); check(await page.locator('#csv').count() === 1, 'CSVボタンがない');
  } }
]};
