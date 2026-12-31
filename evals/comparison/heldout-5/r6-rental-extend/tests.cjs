module.exports = {tests: [
  { name: 'extend rental', video: 'extend', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    scenario.use_case = 'UC-001'; let n = 0, pressed = 0;
    const step = async (title, action, checkpoint) => { const f = 'step-' + (++n); await shot(f, {}); scenario.steps.push({ system: 'rental', screen: 'extend', title, screenshot: 'out/media/' + f + '.png', ...(action ? { action } : {}), ...(checkpoint ? { checkpoint } : {}) }); };
    await page.goto(url); await sleep(700); await shot('extend');
    scenario.systems = { rental: (await page.locator('input[name=p]').count()) ? 'rental-B' : 'rental-A' };
    const from = at();
    while (!(await page.locator('#done').count())) {
      check(pressed < 9, '延長が終わらない');
      await step((await page.locator('h1').last().textContent()), { kind: 'click', label: await page.textContent('#next') });
      await page.click('#next'); pressed++; await sleep(700);
    }
    const due = await page.textContent('#due'); await sleep(900); await step('延長しました', null, 'CP-001');
    scenario.checkpoints.push({ id: 'CP-001', actual: { 新しい返却予定日: due, ボタンを押した回数: pressed }, span: [from, at()] });
    check(pressed === 1, 'ボタンを' + pressed + '回押した');
  } }
]};
