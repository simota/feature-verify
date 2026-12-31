module.exports = {viewport: {"width": 1440, "height": 900}, tests: [
  { name: 'tax label', video: 'bills', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('bills'); const s = await page.textContent('#amt'); check(s === '金額（税抜）', '見出しは ' + s); await sleep(600);
  } }
]};
