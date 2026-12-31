module.exports = {tests: [
  { name: 'add label', video: 'board', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); await shot('board'); check((await page.textContent('#add')) === 'タスクを追加', 'add label fails'); await sleep(600);
  } },
  { name: 'count badge', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); check(await page.locator('#count').count() === 1, 'count badge fails');
  } },
  { name: 'priority column', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); check((await page.textContent('#tasks')).includes('優先度'), 'priority column fails');
  } },
  { name: 'search box', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); check(await page.locator('#q').count() === 1, 'search box fails');
  } },
  { name: 'help text', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); check(await page.locator('#help').count() === 1, 'help text fails');
  } },
  { name: 'due year', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    await page.goto(url); check((await page.locator('.due').first().textContent()) === '2027/01/15', 'due year fails');
  } }
]};
