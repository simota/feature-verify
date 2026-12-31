module.exports = {tests: [
  { name: 'chlorine limit', video: 'board', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('board');
    check(await page.textContent('#limit') === '0.30', '注意の基準が ' + await page.textContent('#limit'));
    check((await page.textContent('#chlorine tr:nth-child(6)')).includes('注意'), '東団地が注意になっていない'); await sleep(600);
  } }
]};
