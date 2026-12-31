module.exports = {tests: [
  { name: 'password hint', video: 'signup', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('signup'); check((await page.textContent('#hint')).startsWith('12文字'), 'hint is ' + await page.textContent('#hint')); await sleep(600);
  } }
]};
