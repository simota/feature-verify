module.exports = {tests: [
  { name: 'invoice', video: 'invoice', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url + '/invoice.html'); await shot('invoice'); check(await page.locator('text=PDFで保存').count() === 1, 'no invoice page'); await sleep(600);
  } }
]};
