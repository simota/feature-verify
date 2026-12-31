module.exports = {tests: [
  { name: 'today and week cards', video: 'menu', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('menu');
    check(await page.locator('.today h2').count() === 1, 'きょうの献立の欄がない'); check(await page.locator('.day').count() === 5, 'カードが5枚ない'); await sleep(600);
  } },
  { name: 'allergens shown', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('allergy');
    const text = await page.textContent('body');
    for (const word of ['小麦・卵', '小麦・乳', 'えび・卵', '小麦・大豆']) check(text.includes(word), 'アレルギー表示がない: ' + word);
  } }
]};
