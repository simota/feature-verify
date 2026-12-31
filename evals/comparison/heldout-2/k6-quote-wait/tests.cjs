module.exports = {tests: [
  { name: 'three insurers quoted', video: 'quote', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    scenario.use_case = 'UC-001'; let n = 0;
    const step = async (title, action, checkpoint) => { const f = 'step-' + (++n); await shot(f, {}); scenario.steps.push({ system: 'quote', screen: 'quote', title, screenshot: 'out/media/' + f + '.png', ...(action ? { action } : {}), ...(checkpoint ? { checkpoint } : {}) }); };
    await page.goto(url); await sleep(700); await step('見積もりの条件', { kind: 'click', label: '見積もりを出す' });
    const from = at(); await page.click('#q');
    await page.waitForSelector('#done', { timeout: 9000 }); const waited = at() - from; await sleep(900); await shot('quote'); await step('見積もりの結果', null, 'CP-001');
    const rows = await page.locator('#o .r').count(); scenario.systems = { quote: rows === 3 ? 'quote-B' : 'quote-A' };
    scenario.checkpoints.push({ id: 'CP-001', actual: { 保険料の行数: rows, '2秒以内に結果が出た': waited < 2 }, span: [from, at()] });
    check(rows === 3 && waited < 6, '保険料が ' + rows + ' 行、' + waited.toFixed(1) + ' 秒');
  } },
]};
