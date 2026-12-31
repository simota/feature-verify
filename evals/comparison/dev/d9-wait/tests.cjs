module.exports = {tests: [
  { name: 'search orders', video: 'flow', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    scenario.use_case = 'UC-001'; scenario.systems = { admin: 'admin-A' };
    await page.goto(url); await sleep(900); await shot('step-01', {});
    scenario.steps.push({ system: 'admin', screen: 'search', title: '注文検索', screenshot: 'out/media/step-01.png', action: { kind: 'click', label: '検索する' } });
    const from = at(); await page.click('#go'); await page.waitForSelector('#out table'); await sleep(1200);
    const stock = await page.locator('th', { hasText: '在庫' }).count() > 0; scenario.systems.admin = stock ? 'admin-B' : 'admin-A';
    const rows = await page.locator('#out tr').count() - 1, to = at();
    await shot('done'); await shot('step-02', {});
    scenario.steps.push({ system: 'admin', screen: 'search', title: '検索結果', screenshot: 'out/media/step-02.png', checkpoint: 'CP-001' });
    scenario.checkpoints.push({ id: 'CP-001', actual: { 結果の件数: rows, 在庫の列: stock }, span: [from, to] });
    check(stock, '検索結果に在庫の列がない');
  } }
]};
