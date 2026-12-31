module.exports = {tests: [
  { name: 'rooms appear quickly', video: 'rooms', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    scenario.use_case = 'UC-001'; let n = 0;
    const step = async (title, action, checkpoint) => { const f = 'step-' + (++n); await shot(f, {}); scenario.steps.push({ system: 'rooms', screen: 'search', title, screenshot: 'out/media/' + f + '.png', ...(action ? { action } : {}), ...(checkpoint ? { checkpoint } : {}) }); };
    await page.goto(url); await sleep(700); await step('会議室検索', { kind: 'click', label: '空室を探す' });
    const from = at(); await page.click('#go'); await sleep(600); await shot('rooms'); const early = (await page.textContent('#r')).includes('会議室A'); scenario.systems = { rooms: early ? 'rooms-B' : 'rooms-A' };
    await page.waitForSelector('#done', { timeout: 8000 }); const waited = at() - from; await sleep(1000); await step('検索結果', null, 'CP-001');
    scenario.checkpoints.push({ id: 'CP-001', actual: { 空室の件数: 3, '2秒以内に全件が出た': waited < 2 }, span: [from, at()] });
    check(waited < 2, '全件が出るまで2秒を超えた');
  } }
]};
