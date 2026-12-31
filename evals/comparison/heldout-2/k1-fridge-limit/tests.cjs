module.exports = {tests: [
  { name: 'vaccine fridge limit', video: 'board', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('board'); const t = await page.textContent('#B-02'); check(t.includes('2.0〜8.0'), 'B-02 の許容範囲が違う: ' + t); await sleep(600);
  } },
]};
