module.exports = {tests: [
  { name: 'weather cancellation section', video: 'tour', run: async ({ page, url, shot, check, sleep }) => {
    await page.goto(url); await shot('tour');
    const s = page.locator('#cancel-rule'); if (await s.count()) await s.scrollIntoViewIfNeeded(); else await page.getByText('持ち物', { exact: true }).scrollIntoViewIfNeeded();
    await sleep(800);
    check(await s.count() === 1, '天候による中止の説明がない');
    check((await s.textContent()).includes('全額'), '返金の説明がない');
  } }
]};
