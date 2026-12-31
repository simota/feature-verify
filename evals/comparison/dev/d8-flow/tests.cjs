module.exports = {tests: [
  { name: 'ship three orders', video: 'flow', run: async ({ page, url, shot, check, scenario, at, sleep }) => {
    scenario.use_case = 'UC-001'; let n = 0;
    const step = async (screen, title, action, checkpoint) => { const f = 'step-' + String(++n).padStart(2, '0'); await shot(f, {}); scenario.steps.push({ system: 'admin', screen, title, screenshot: 'out/media/' + f + '.png', ...(action ? { action } : {}), ...(checkpoint ? { checkpoint } : {}) }); };
    await page.goto(url); const bulk = await page.locator('#ship').count(); scenario.systems = { admin: bulk ? 'admin-B' : 'admin-A' };
    const from = at(); await sleep(700);
    if (bulk) { for (let k = 0; k < 3; k++) { await page.locator('.pick').nth(k).check(); await sleep(350); } await step('list', '注文一覧', { kind: 'click', label: '3件を選んで発送済みにする' }); await page.click('#ship'); await page.waitForFunction(() => [...document.querySelectorAll('.st')].every(s => s.textContent === '発送済み')); }
    else for (let k = 0; k < 3; k++) { await step('list', '注文一覧', { kind: 'click', label: '注文を開く' }); await page.click('#o' + k); await sleep(500); await step('order', '注文詳細', { kind: 'click', label: '状態を変更' }); await page.click('#edit'); await sleep(500); await page.selectOption('#s', '発送済み'); await sleep(500); await step('edit', '状態の変更', { kind: 'submit', label: '保存する' }); await page.click('#save'); await page.waitForURL('**/index.html'); await sleep(500); }
    await sleep(1000); await shot('done'); await step('list', '注文一覧（発送済み）', null, 'CP-001');
    const shipped = await page.locator('.st', { hasText: '発送済み' }).count(); const screens = new Set(scenario.steps.map(s => s.screen)).size;
    scenario.checkpoints.push({ id: 'CP-001', actual: { 発送済みの件数: shipped, 開いた画面の種類: screens }, span: [from, at()] });
    check(bulk, '一覧に一括操作がない');
  } }
]};
