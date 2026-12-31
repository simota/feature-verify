module.exports = {viewport: {"width": 1100, "height": 800}, tests: [
  { name: 'bear section', video: 'guide', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('guide');
    const heads = await page.locator('h2').allTextContents();
    check(heads[4] === '5. クマを見かけたとき', '5番目の項目は ' + heads[4]);
    check((await page.textContent('.toc')).includes('クマを見かけたとき'), '目次にない'); await sleep(600);
  } }
]};
