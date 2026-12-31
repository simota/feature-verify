// The reader's browser: every look at a report goes through it, so the operations are logged, not self-reported.
//   node view.cjs SESSION REPORT_DIR open dashboard.html [mobile]   a new page (starts at its top)
//   node view.cjs SESSION REPORT_DIR scroll down|up                 one screen
//   node view.cjs SESSION REPORT_DIR click "visible text" [N]       the Nth element with this text (1 = first)
//   node view.cjs SESSION REPORT_DIR zoom X Y                       doubles the 640x400 area around a point
//   node view.cjs SESSION REPORT_DIR play N                         eight frames, in order, of the page's Nth video
// Prints the picture to open. SESSION.jsonl keeps the operations.
const { chromium } = require('playwright'), fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');
const [, , session, report, op, ...args] = process.argv;
const log = session + '.jsonl';
const past = fs.existsSync(log) ? fs.readFileSync(log, 'utf8').trim().split('\n').filter(Boolean).map(JSON.parse) : [];
const now = { op, args };
const all = [...past, now];
const start = all.map(a => a.op).lastIndexOf('open');
if (start < 0) { console.log('open a page first'); process.exit(1); }
(async () => {
  const browser = await chromium.launch();
  const mobile = all[start].args[1] === 'mobile';
  const viewport = mobile ? { width: 390, height: 844 } : { width: 1280, height: 800 };
  const page = await browser.newPage({ viewport, deviceScaleFactor: mobile ? 2 : 1 });
  let note = '', picture = `${session}-${String(all.length).padStart(2, '0')}.png`, done = false;
  for (const a of all.slice(start)) {
    const last = a === now;
    if (a.op === 'open') await page.goto('file://' + path.resolve(report, a.args[0]));
    else if (a.op === 'scroll') await page.evaluate(d => window.scrollBy({ top: d * innerHeight * 0.9, behavior: 'instant' }), a.args[0] === 'up' ? -1 : 1);
    else if (a.op === 'click') {
      const found = page.getByText(a.args[0], { exact: false }).filter({ visible: true });
      const n = Number(a.args[1] || 1) - 1;
      if (await found.count() <= n) { if (last) note = `nothing visible says "${a.args[0]}"`; continue; }
      const target = await found.nth(n).evaluate(e => { const l = e.closest('a'); return l && l.getAttribute('target') ? l.getAttribute('href') : null; });
      if (target && !target.startsWith('#')) await page.goto('file://' + path.resolve(report, target)); else await found.nth(n).click({ force: true });
    } else if (last && a.op === 'zoom') {
      const [x, y] = a.args.map(Number), w = Math.min(640, viewport.width), h = 400;
      const clip = { x: Math.max(0, Math.min(viewport.width - w, x - w / 2)), y: Math.max(0, Math.min(viewport.height - h, y - h / 2)), width: w, height: h };
      await page.waitForTimeout(200);
      const shot = await page.screenshot({ clip });
      fs.writeFileSync(picture, shot);
      if (!mobile) execFileSync('convert', [picture, '-resize', '200%', picture]);
      done = true;
    } else if (last && a.op === 'play') {
      const sources = await page.locator('video').evaluateAll(v => v.map(e => e.currentSrc || e.src || (e.querySelector('source') || {}).src));
      const src = sources[Number(a.args[0] || 1) - 1];
      if (!src) note = `the page has ${sources.length} videos`;
      else {
        const file = decodeURIComponent(new URL(src).pathname);
        const length = Number(execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', file]));
        execFileSync('ffmpeg', ['-v', 'error', '-y', '-i', file, '-vf', `fps=8/${length},scale=960:-1,tile=2x4`, '-frames:v', '1', picture]);
        note = `eight frames of a ${length.toFixed(1)} s video, left to right, top to bottom`; done = true;
      }
    }
    await page.waitForTimeout(120);
  }
  if (!done) await page.screenshot({ path: picture });
  fs.appendFileSync(log, JSON.stringify({ ...now, ...(note ? { note } : {}) }) + '\n');
  const at = await page.evaluate(() => [Math.round(scrollY), document.documentElement.scrollHeight]);
  console.log(`${picture}${note ? '\n' + note : ''}\nscrolled to ${at[0]} of ${at[1]} px`);
  await browser.close();
})();
