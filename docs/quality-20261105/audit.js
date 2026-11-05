// Accessibility, layout, focus and Web-vitals audit of dashboard.html and summary.html (axe-core 4.10.2 + Playwright).
// Fixed before any change on 2026-11-05; see docs/quality-sqi-20261105.md for how it is run.
// usage: node audit.js <reportRootWith en/ ja/> <outJson> [shotsDir]
const { chromium } = require('playwright');
const fs = require('fs'); const path = require('path');
const axeSrc = fs.readFileSync(process.env.AXE || require.resolve('axe-core/axe.min.js'), 'utf8');
const [root, outJson, shots] = process.argv.slice(2);
(async () => {
  const browser = await chromium.launch();
  const results = [];
  for (const lang of ['en', 'ja']) for (const page of ['dashboard', 'summary'])
  for (const [vw, vh] of [[1280, 900], [375, 812]]) for (const scheme of ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: vw, height: vh }, colorScheme: scheme, bypassCSP: true, reducedMotion: 'reduce' });
    const p = await ctx.newPage();
    const errors = []; p.on('console', m => { if (m.type() === 'error') errors.push(m.text()); }); p.on('pageerror', e => errors.push(String(e)));
    const t0 = Date.now();
    await p.addInitScript(() => { window.__cls = 0; window.__lcp = 0;
      new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; }).observe({ type: 'layout-shift', buffered: true });
      new PerformanceObserver(l => { for (const e of l.getEntries()) window.__lcp = e.startTime; }).observe({ type: 'largest-contentful-paint', buffered: true }); });
    await p.goto('file://' + path.resolve(root, lang, page + '.html'), { waitUntil: 'load' });
    const loadMs = Date.now() - t0;
    await p.waitForTimeout(300);
    const vitals = await p.evaluate(() => ({ cls: +window.__cls.toFixed(4), lcp: Math.round(window.__lcp) }));
    await p.evaluate(axeSrc);
    const axe = await p.evaluate(async () => {
      const r = await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] } });
      return r.violations.map(v => ({ id: v.id, impact: v.impact, nodes: v.nodes.length, sample: v.nodes.slice(0, 3).map(n => n.target.join(' ') + ' :: ' + (n.failureSummary || '').split('\n').slice(1, 2).join('')) }));
    });
    const layout = await p.evaluate(() => {
      const de = document.documentElement;
      const over = [...document.querySelectorAll('body *')].filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.right > de.clientWidth + 1 && getComputedStyle(e).position !== 'fixed' && !e.closest('[style*=overflow],pre,table,.scroll,svg') ; }).length;
      const small = [...document.querySelectorAll('a[href],button,summary,input,select,[tabindex]:not([tabindex="-1"])')].filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && (r.width < 24 || r.height < 24) && !(e.tagName === 'A' && getComputedStyle(e).display === 'inline'); }).length;
      const clipped = [...document.querySelectorAll('body *')].filter(e => { const s = getComputedStyle(e); return s.overflow === 'hidden' && s.textOverflow !== 'ellipsis' && e.scrollWidth > e.clientWidth + 1 && e.children.length === 0 && e.textContent.trim(); }).length;
      const fonts = new Set([...document.querySelectorAll('body *')].filter(e => e.childNodes.length && [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())).map(e => getComputedStyle(e).fontSize));
      return { hScroll: de.scrollWidth > de.clientWidth, docWidth: de.scrollWidth, overflowingEls: over, smallTargets: small, clippedText: clipped, distinctFontSizes: fonts.size, fontSizes: [...fonts].sort() };
    });
    // keyboard focus visibility
    const focus = await p.evaluate(() => {
      const els = [...document.querySelectorAll('a[href],button,summary,input,select,textarea,[tabindex]:not([tabindex="-1"])')].filter(e => e.getClientRects().length);
      let invisible = 0; const samples = [];
      for (const e of els) {
        const before = getComputedStyle(e); const b = before.outlineStyle + before.outlineWidth + before.boxShadow + before.backgroundColor + before.borderColor;
        e.focus({ focusVisible: true });
        const a = getComputedStyle(e); const af = a.outlineStyle + a.outlineWidth + a.boxShadow + a.backgroundColor + a.borderColor;
        if (document.activeElement === e && (af === b) && a.outlineStyle === 'none') { invisible++; if (samples.length < 3) samples.push(e.outerHTML.slice(0, 80)); }
      }
      return { focusable: els.length, noFocusIndicator: invisible, samples };
    });
    const id = `${lang}-${page}-${vw}-${scheme}`;
    if (shots && lang === 'en' || (shots && vw === 1280 && scheme === 'light')) await p.screenshot({ path: path.join(shots, id + '.png'), fullPage: true });
    results.push({ id, loadMs, vitals, errors, axe, layout, focus });
    await ctx.close();
  }
  await browser.close();
  fs.writeFileSync(outJson, JSON.stringify(results, null, 1));
  for (const r of results) console.log(r.id, 'axe', r.axe.map(v => `${v.id}(${v.impact}):${v.nodes}`).join(',') || '-', '| hScroll', r.layout.hScroll, 'over', r.layout.overflowingEls, 'small', r.layout.smallTargets, 'clip', r.layout.clippedText, 'fonts', r.layout.distinctFontSizes, '| focus', r.focus.focusable, 'nofocus', r.focus.noFocusIndicator, '| err', r.errors.length, '| cls', r.vitals.cls, 'lcp', r.vitals.lcp, '|', r.loadMs + 'ms');
})();
