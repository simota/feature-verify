module.exports = {tests: [
  { name: 'double click sends once', video: 'contact', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await page.click('#send'); await page.click('#send'); await shot('contact'); const n = await page.getAttribute('body', 'data-sent'); check(n === '1', '送信回数は ' + n + ' 回'); await sleep(600);
  } }
]};
