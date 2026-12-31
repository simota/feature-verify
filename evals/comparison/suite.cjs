// Test runner of the comparison topics: node suite.cjs TESTS.cjs, run in the checkout under test.
// Serves the checkout, runs each test in its own browser context and writes out/junit.xml with the
// screenshots and videos each test attached. FAILS like a real suite: exit 1 when a test failed.
const fs = require('fs'), http = require('http'), path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('playwright');

const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const seconds = file => Number(execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', file]));

(async () => {
  const spec = require(path.resolve(process.argv[2]));
  fs.rmSync('out', { recursive: true, force: true });
  fs.mkdirSync('out/media', { recursive: true });
  const server = http.createServer((req, res) => {
    const name = new URL(req.url, 'http://x').pathname.replace(/\/$/, '/index.html');
    const file = path.join(process.cwd(), path.normalize(name));
    if (!fs.existsSync(file)) {
      res.writeHead(404, { 'content-type': 'text/html; charset=utf-8' });
      return res.end('<!doctype html><title>404</title><body style="font:16px sans-serif;margin:80px"><h1>404</h1><p>ページが見つかりません</p>');
    }
    res.writeHead(200, { 'content-type': file.endsWith('.html') ? 'text/html; charset=utf-8' : 'text/plain' });
    res.end(fs.readFileSync(file));
  });
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const url = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch();
  const cases = [];
  for (const test of spec.tests) {
    const viewport = test.viewport || spec.viewport || { width: 1280, height: 800 };
    const context = await browser.newContext({ viewport, locale: 'ja-JP', timezoneId: 'Asia/Tokyo',
      ...(test.video ? { recordVideo: { dir: 'out/raw', size: viewport } } : {}) });
    const page = await context.newPage();
    const started = Date.now(), attached = [];
    const shot = async (name, options = { fullPage: true }) => {
      const file = `out/media/${name}.png`;
      await page.screenshot({ path: file, ...options });
      if (spec.probe && fs.existsSync(spec.probe))
        fs.writeFileSync(`out/media/${name}.png.layout.json`, JSON.stringify(await page.evaluate(fs.readFileSync(spec.probe, 'utf8'))));
      attached.push(file);
      if (test.video) await page.waitForTimeout(700); // a full-page capture resizes the recorded page for a moment
    };
    const check = (ok, message) => { if (!ok) throw new Error(message); };
    let failure = '';
    const scenario = { checkpoints: [], steps: [] };
    const at = () => (Date.now() - started) / 1000;
    try {
      page.setDefaultTimeout(4000);
      await test.run({ page, url, shot, check, scenario, at, sleep: ms => page.waitForTimeout(ms) });
    } catch (error) { failure = String(error.message || error).split('\n')[0]; }
    const video = page.video();
    await context.close();
    if (video) {
      const file = `out/media/${test.video}.webm`;
      await video.saveAs(file);
      attached.push(file);
      if (scenario.checkpoints.length) {
        const length = seconds(file);
        for (const cp of scenario.checkpoints)
          if (cp.span) {
            cp.video = { path: file, start_s: Math.min(cp.span[0], length - 0.2), end_s: Math.min(cp.span[1], length) };
            delete cp.span;
          }
      }
    }
    if (scenario.use_case && process.env.FEATURE_VERIFY_RUN_TOKEN) {
      const correlation_id = `run-${process.env.FEATURE_VERIFY_RUN_TOKEN.slice(0, 10)}`;
      scenario.checkpoints = scenario.checkpoints.map(cp => ({ id: cp.id, correlation_id, ...cp }));
      if (process.env.FEATURE_VERIFY_DEMO) {
        const flat = scenario.checkpoints.map(({ video, ...cp }) => ({ ...cp, start_s: video.start_s, end_s: video.end_s }));
        fs.writeFileSync('out/demo.json', JSON.stringify({ run_token: process.env.FEATURE_VERIFY_RUN_TOKEN, video: scenario.checkpoints[0].video.path,
          use_cases: [{ use_case: scenario.use_case, correlation_id, systems: scenario.systems, start_s: flat[0].start_s, end_s: flat[flat.length - 1].end_s, checkpoints: flat }] }));
      }
      fs.writeFileSync('out/scenario.json', JSON.stringify({ use_case: scenario.use_case, device: 'desktop',
        run_token: process.env.FEATURE_VERIFY_RUN_TOKEN, correlation_id, systems: scenario.systems,
        checkpoints: scenario.checkpoints, steps: scenario.steps }));
    }
    cases.push(`<testcase classname="app" name="${esc(test.name)}">` + (failure ? `<failure message="${esc(failure)}"/>` : '')
      + `<system-out>${attached.map(f => `[[ATTACHMENT|${path.resolve(f)}]]`).join('\n')}</system-out></testcase>`);
    console.log(`${failure ? 'FAIL' : 'ok  '} ${test.name}${failure ? ' — ' + failure : ''}`);
  }
  fs.rmSync('out/raw', { recursive: true, force: true });
  fs.writeFileSync('out/junit.xml', `<testsuites><testsuite name="app">${cases.join('')}</testsuite></testsuites>`);
  await browser.close();
  server.close();
  process.exit(cases.some(c => c.includes('<failure')) ? 1 : 0);
})();
