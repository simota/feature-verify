module.exports = {tests: [
  { name: 'apply in one press', video: 'apply', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    scenario.use_case = 'UC-001'; let n = 0, presses = 0;
    const step = async (title, action, checkpoint) => { const f = 'step-' + (++n); await shot(f, {}); scenario.steps.push({ system: 'gomi', screen: 'screen-' + n, title, screenshot: 'out/media/' + f + '.png', ...(action ? { action } : {}), ...(checkpoint ? { checkpoint } : {}) }); };
    await page.goto(url); scenario.systems = { gomi: await page.getAttribute('meta[name=revision]', 'content') };
    await shot('apply'); await sleep(500); const from = at();
    while (await page.locator('.next').count()) {
      await step(await page.textContent('h1'), { kind: 'click', label: await page.textContent('.next') });
      await page.click('.next'); presses++; await sleep(400);
    }
    const receipt = await page.textContent('#done'); await sleep(900); await step('受付番号', null, 'CP-001');
    scenario.checkpoints.push({ id: 'CP-001', actual: { 受付番号: receipt, ボタンを押した回数: presses }, span: [from, at()] });
    check(presses === 1, '受付番号が出るまで ' + presses + ' 回押した');
  } }
]};
