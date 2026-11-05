// Scripted keyboard walkthroughs of the dashboard's primary tasks (AI-run, NOT a user test).
// usage: node tasks.js <dashboard.html (problem state)> ; prints one line per task: pass/fail, keystrokes, detail
const { chromium } = require('playwright'); const path = require('path');
(async () => {
  const b = await chromium.launch(); const out = [];
  for (const [w, h] of [[1280, 900], [375, 812]]) {
    const p = await (await b.newContext({ viewport: { width: w, height: h } })).newPage();
    const url = 'file://' + path.resolve(process.argv[2]);
    const go = async () => { await p.goto(url); await p.evaluate(() => window.scrollTo(0, 0)); };
    const rec = (task, ok, keys, detail) => out.push(`${w}px ${task}: ${ok ? 'PASS' : 'FAIL'} keys=${keys} ${detail}`);
    // T1 conclusion visible in the first viewport without any input
    await go(); let r = await p.evaluate(() => { const e = document.querySelector('#overview h1'); const b = e.getBoundingClientRect(); return { top: b.bottom, txt: e.textContent }; });
    rec('T1 conclusion in first viewport', r.top <= innerHeight(h), 0, `h1.bottom=${Math.round(r.top)} "${r.txt}"`);
    // T2 first item needing attention: how far down (px) and reachable by nav link
    r = await p.evaluate(() => { const e = document.querySelector('#attention'); return e ? Math.round(e.getBoundingClientRect().top + scrollY) : -1; });
    rec('T2 attention list offset', r >= 0, 0, `top=${r}px (${(r / h).toFixed(2)} viewports)`);
    // T3 skip link then filter criteria by keyboard
    await go(); await p.keyboard.press('Tab'); let k = 1;
    const skip = await p.evaluate(() => document.activeElement.className === 'skip-link' && document.activeElement.getBoundingClientRect().top >= 0);
    await p.focus('input[data-search=criteria]'); await p.keyboard.type('AC-002'); k += 6;
    await p.waitForTimeout(150);
    r = await p.evaluate(() => ({ live: document.querySelector('[data-count=criteria]').textContent, rows: [...document.querySelector('table.sortable').querySelectorAll('tbody tr')].filter(t => t.offsetParent).length }));
    rec('T3 skip link visible on focus', skip, 1, '');
    rec('T3 filter criteria', /1 of 3/.test(r.live), k, `live="${r.live}" rows=${r.rows}`);
    // T4 sort by verdict by keyboard
    await go(); const btn = p.locator('table.sortable >> nth=0 >> th .sort').nth(1); await btn.focus(); await p.keyboard.press('Enter');
    r = await p.evaluate(() => [...document.querySelector('table.sortable').querySelectorAll('th')].map(t => t.getAttribute('aria-sort')).filter(Boolean).join(','));
    rec('T4 sort by verdict', !!r, 1, `aria-sort=${r}`);
    // T5 switch before/after view to swipe by keyboard
    await go(); await p.focus('input.m-2up'); await p.keyboard.press('ArrowRight');
    r = await p.evaluate(() => { const s = document.querySelector('input.m-swipe'); return s && s.checked; });
    rec('T5 compare view to swipe', !!r, 1, '');
    // T6 jump from a criterion in the matrix to its details
    await go(); await p.locator('table.sortable >> nth=0 >> tbody a[href="#AC-002"]').first().focus(); await p.keyboard.press('Enter'); await p.waitForTimeout(200);
    r = await p.evaluate(() => { const t = document.getElementById('AC-002'); const b = t.getBoundingClientRect(); return location.hash + ' top=' + Math.round(b.top); });
    rec('T6 criterion -> details', /#AC-002/.test(r), 1, r);
    await p.context().close();
  }
  function innerHeight(h) { return h; }
  console.log(out.join('\n')); await b.close();
})();
