module.exports = {tests: [
  { name: 'renew three books', video: 'renew', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    scenario.use_case = 'UC-001'; let n = 0, clicks = 0;
    const step = async (title, action, checkpoint) => { const f = 'step-' + (++n); await shot(f, {}); scenario.steps.push({ system: 'library', screen: 'loans', title, screenshot: 'out/media/' + f + '.png', ...(action ? { action } : {}), ...(checkpoint ? { checkpoint } : {}) }); };
    const press = async (title, selector, label) => { await step(title, { kind: 'click', label }); await page.locator(selector).first().click(); clicks++; await sleep(300); if (clicks === 2) await shot('renew'); };
    await page.goto(url); await sleep(600);
    const together = await page.locator('#all').count() === 1; scenario.systems = { library: together ? 'loans-2' : 'loans-1' };
    const from = at();
    if (together) { await press('借りている本', '#all', 'まとめて延長'); await press('延長の確認', '.yes', 'はい'); }
    else for (const k of [1, 2, 3]) { await press('借りている本', '.one', '延長する'); await press(k + '冊目の確認', '.yes', 'はい'); await press(k + '冊目の完了', '.close', '閉じる'); }
    await step('延長後の一覧', null, 'CP-001'); await sleep(1000);
    const done = await page.getByText('延長済み').count();
    scenario.checkpoints.push({ id: 'CP-001', actual: { 延長された本の数: done, '3回以内の操作で終わった': clicks <= 3 }, span: [from, at()] });
    check(done === 3, '3冊とも延長されていない'); check(clicks <= 3, clicks + '回の操作が必要だった');
  } }
]};
