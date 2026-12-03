/* Run the actual progress SCRIPT against a small DOM adapter.
 * This checks update state transitions, not browser rendering or accessibility.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
// Python passes the actual progress.SCRIPT through stdin; no copied script can drift.
const script = fs.readFileSync(0, 'utf8');
let count = 0;
function harness(options = {}) {
  const h = { time: 10000, timers: new Map(), requests: 0, reloads: 0, replacements: 0,
    selection: { isCollapsed: true }, response: {}, storage: options.storage || new Map(), scroll: [] };
  let timerId = 0;
  class Element {
    constructor(id, attrs = {}) { this.id = id; this.attrs = { ...attrs }; this.listeners = {}; this.textContent = ''; this.disabled = false; this.tagName = 'DIV'; }
    getAttribute(key) { return this.attrs[key] ?? null; }
    setAttribute(key, val) { this.attrs[key] = val; }
    addEventListener(type, callback) { (this.listeners[type] ||= []).push(callback); }
    contains(node) { return node === this || (node && node.parent === this); }
    querySelectorAll() { return []; }
    querySelector() { return this.unsafe ? {} : null; }
    replaceWith(node) { h.content = node; h.elements[this.id] = node; h.replacements++; }
    focus() { h.doc.activeElement = this; }
    getBoundingClientRect() { return { top: 0, bottom: 400 }; }
  }
  h.Element = Element;
  const labels = ['pause', 'resume', 'auto-done', 'auto-unavailable', 'refresh', 'retry', 'reload',
    'pause-reload', 'resume-reload', 'update-active', 'update-paused', 'update-loading', 'update-error',
    'update-deferred', 'update-waiting', 'update-done', 'update-context', 'update-local', 'update-local-active', 'update-storage'];
  h.panel = new Element('progress-updates', Object.fromEntries(labels.map(label => ['data-' + label, label])));
  h.content = new Element('progress-content', { 'data-context': 'same', 'data-source': 'a'.repeat(64),
    'data-updated': '1', 'data-title': 'Initial', 'data-finished': 'false' });
  h.toggle = new Element('progress-toggle'); h.toggle.tagName = 'BUTTON'; h.toggle.parent = h.panel;
  h.refresh = new Element('progress-refresh'); h.refresh.tagName = 'BUTTON'; h.refresh.parent = h.panel;
  h.status = new Element('progress-status');
  h.elements = Object.fromEntries([h.panel, h.content, h.toggle, h.refresh, h.status].map(e => [e.id, e]));
  const policy = new Element('csp', { content: 'same policy' });
  h.doc = new Element('document'); h.doc.readyState = 'complete'; h.doc.hidden = !!options.hidden;
  h.doc.body = new Element('body'); h.doc.activeElement = h.doc.body;
  h.doc.getElementById = id => h.elements[id] || null;
  h.doc.querySelector = () => policy;
  h.doc.importNode = incoming => new Element(incoming.id, incoming.attrs);
  h.win = new Element('window'); h.win.getSelection = () => h.selection;
  h.win.scrollX = 0; h.win.scrollY = 350;
  h.win.scrollBy = (...args) => h.scroll.push(['by', ...args]);
  h.win.scrollTo = (...args) => h.scroll.push(['to', ...args]);
  h.next = attrs => new Element('progress-content', { ...h.content.attrs, 'data-updated': '2', ...attrs });
  h.incoming = h.next();
  h.click = element => (element.listeners.click || []).forEach(fn => fn({ target: element }));
  h.event = (target, name) => (target.listeners[name] || []).forEach(fn => fn({ target }));
  h.polling = () => [...h.timers.values()].filter(t => t.delay === 5000).length;
  h.fire = (delay, elapsed = delay) => {
    const found = [...h.timers].find(([, t]) => t.delay === delay);
    assert.ok(found, 'expected timer ' + delay); h.timers.delete(found[0]); h.time += elapsed; found[1].fn();
  };
  const context = {
    document: h.doc, window: h.win,
    location: { protocol: options.local ? 'file:' : 'http:', pathname: '/report/progress.html', href: 'http://localhost/report/progress.html', reload: () => h.reloads++ },
    sessionStorage: {
      getItem: key => { if (options.blockStorage) throw Error('blocked'); return h.storage.get(key) ?? null; },
      setItem: (key, value) => { if (options.blockStorage || h.failStorage) throw Error('blocked'); h.storage.set(key, value); },
      removeItem: key => h.storage.delete(key)
    },
    setTimeout: (fn, delay) => { const id = ++timerId; h.timers.set(id, { fn, delay }); return id; },
    clearTimeout: id => h.timers.delete(id), Date: { now: () => h.time }, AbortController,
    fetch: async (_url, init) => {
      h.requests++; h.fetchOptions = init;
      if (h.waitFetch) await new Promise(resolve => { h.resolveFetch = resolve; });
      if (h.response.error) throw Error('offline');
      return { ok: h.response.ok !== false, text: async () => 'generated HTML' };
    },
    DOMParser: class { parseFromString() { return {
      getElementById: () => h.incoming,
      querySelector: selector => selector.includes('Content-Security-Policy')
        ? (h.response.policy === false ? null : new Element('csp', { content: h.response.policy || 'same policy' }))
        : (h.response.marker === false ? null : {})
    }; } }
  };
  vm.runInNewContext(script, context);
  return h;
}
const settle = async () => { for (let n = 0; n < 6; n++) await Promise.resolve(); };
async function test(name, fn) { await fn(); count++; process.stdout.write('ok ' + name + '\n'); }
(async () => {
  await test('HTTP starts polling and exposes controls', async () => {
    const h = harness(); assert.equal(h.panel.hidden, false); assert.equal(h.polling(), 1);
    assert.equal(h.toggle.getAttribute('aria-pressed'), 'true'); assert.equal(h.status.textContent, 'update-active');
  });
  await test('pause persists across a new page and manual refresh preserves pause', async () => {
    const h = harness(); h.click(h.toggle); assert.equal(h.polling(), 0);
    const next = harness({ storage: h.storage }); assert.equal(next.polling(), 0);
    next.click(next.refresh); assert.equal(next.refresh.disabled, true); await settle();
    assert.equal(next.replacements, 1); assert.equal(next.polling(), 0); assert.equal(next.status.textContent, 'update-paused');
  });
  await test('failed HTTP update retains content and retry succeeds', async () => {
    const h = harness(); h.response.error = true; h.click(h.refresh); await settle();
    assert.equal(h.replacements, 0); assert.equal(h.status.textContent, 'update-error'); assert.equal(h.polling(), 0);
    assert.equal(h.refresh.textContent, 'retry'); assert.equal(h.toggle.textContent, 'resume');
    h.response.error = false; h.click(h.refresh); await settle();
    assert.equal(h.replacements, 1); assert.equal(h.polling(), 1); assert.equal(h.panel.getAttribute('data-error'), 'false');
  });
  await test('resume after failure retries without an extra toggle', async () => {
    const h = harness(); h.response.error = true; h.click(h.refresh); await settle();
    h.response.error = false; h.click(h.toggle); await settle();
    assert.equal(h.requests, 2); assert.equal(h.toggle.getAttribute('aria-pressed'), 'true');
  });
  await test('focused evidence link defers replacement until focus leaves', async () => {
    const h = harness(); const link = new h.Element('link'); link.parent = h.content; link.tagName = 'A'; h.doc.activeElement = link;
    h.fire(5000); await settle(); assert.equal(h.replacements, 0); assert.equal(h.status.textContent, 'update-deferred');
    h.doc.activeElement = h.doc.body; h.event(h.doc, 'focusout'); h.fire(0);
    assert.equal(h.replacements, 1); assert.equal(h.doc.activeElement, h.doc.body);
  });
  await test('text selection defers replacement until cleared', async () => {
    const h = harness(); h.selection = { isCollapsed: false, anchorNode: h.content };
    h.fire(5000); await settle(); assert.equal(h.replacements, 0);
    h.selection = { isCollapsed: true }; h.event(h.doc, 'selectionchange'); assert.equal(h.replacements, 1);
  });
  await test('a failure discards deferred content and focus changes cannot erase the error', async () => {
    const h = harness(); h.selection = { isCollapsed: false, anchorNode: h.content };
    h.fire(5000); await settle(); assert.equal(h.status.textContent, 'update-deferred');
    h.response.error = true; h.fire(5000); await settle(); assert.equal(h.status.textContent, 'update-error');
    h.selection = { isCollapsed: true }; h.event(h.doc, 'selectionchange');
    assert.equal(h.replacements, 0); assert.equal(h.status.textContent, 'update-error'); assert.equal(h.polling(), 0);
  });
  await test('no overlapping requests and pause during request prevents automatic replacement', async () => {
    const h = harness(); h.waitFetch = true; h.fire(5000); h.click(h.refresh);
    assert.equal(h.requests, 1); h.click(h.toggle); h.resolveFetch(); await settle();
    assert.equal(h.replacements, 0); assert.equal(h.status.textContent, 'update-paused'); assert.equal(h.polling(), 0);
  });
  await test('completed records stop polling but leave manual update available', async () => {
    const h = harness(); h.incoming = h.next({ 'data-finished': 'true' }); h.click(h.refresh); await settle();
    assert.equal(h.toggle.disabled, true); assert.equal(h.polling(), 0); assert.equal(h.refresh.disabled, false);
    assert.equal(h.status.textContent, 'update-done');
  });
  for (const [name, configure, message] of [
    ['changed verification context', h => h.incoming.attrs['data-context'] = 'other', 'update-context'],
    ['changed script policy', h => h.response.policy = 'other policy', 'update-context'],
    ['missing progress marker', h => h.response.marker = false, 'update-error'],
    ['missing source digest', h => h.incoming.attrs['data-source'] = '', 'update-error'],
    ['stale response', h => h.incoming.attrs['data-updated'] = '0', 'update-error'],
    ['unexpected executable content', h => h.incoming.unsafe = true, 'update-error'],
  ]) await test('rejects ' + name, async () => {
    const h = harness(); configure(h); h.click(h.refresh); await settle();
    assert.equal(h.replacements, 0); assert.equal(h.status.textContent, message); assert.equal(h.polling(), 0);
  });
  await test('hidden page does not poll until visible', async () => {
    const h = harness({ hidden: true }); assert.equal(h.polling(), 0);
    h.doc.hidden = false; h.event(h.doc, 'visibilitychange'); assert.equal(h.polling(), 1);
  });
  await test('local file starts paused and explicit start reloads after idle time', async () => {
    const h = harness({ local: true }); assert.equal(h.polling(), 0); assert.equal(h.toggle.disabled, false);
    assert.equal(h.status.textContent, 'update-local'); h.click(h.toggle); assert.equal(h.reloads, 0); assert.equal(h.polling(), 1);
    h.fire(5000); assert.equal(h.reloads, 1); assert.equal(h.requests, 0);
    const next = harness({ local: true, storage: h.storage }); assert.equal(next.polling(), 1);
    assert.deepEqual(next.scroll, [['to', 0, 350]]); next.click(next.toggle); assert.equal(next.polling(), 0);
    assert.equal(harness({ local: true, storage: next.storage }).polling(), 0);
  });
  await test('local automatic reload waits for selection and interaction', async () => {
    const h = harness({ local: true }); h.click(h.toggle); h.selection = { isCollapsed: false };
    h.fire(5000); assert.equal(h.reloads, 0); assert.equal(h.status.textContent, 'update-waiting');
    h.selection = { isCollapsed: true }; h.time += 4000; h.event(h.doc, 'keydown'); h.fire(5000, 1000);
    assert.equal(h.reloads, 0); assert.equal(h.status.textContent, 'update-waiting'); h.fire(5000);
    assert.equal(h.reloads, 1);
  });
  await test('unavailable storage prevents unsafe local automatic reload and permits manual reload', async () => {
    const h = harness({ local: true, blockStorage: true }); assert.equal(h.toggle.disabled, true);
    assert.equal(h.polling(), 0); assert.equal(h.status.textContent, 'update-storage');
    h.click(h.refresh); assert.equal(h.reloads, 1);
  });
  await test('storage failing before local reload stops automatic reload safely', async () => {
    const h = harness({ local: true }); h.click(h.toggle); h.failStorage = true; h.fire(5000);
    assert.equal(h.reloads, 0); assert.equal(h.toggle.disabled, true); assert.equal(h.status.textContent, 'update-storage');
    h.click(h.refresh); assert.equal(h.reloads, 1);
  });
  await test('local restoration cannot cross verification contexts', async () => {
    const storage = new Map([['feature-verify-progress-paused:/report/progress.html:position', JSON.stringify({context:'other',x:0,y:1000})]]);
    const h = harness({ local:true, storage }); assert.deepEqual(h.scroll, []);
  });
  process.stdout.write(`${count} control-state checks passed (DOM adapter; not a browser).\n`);
})().catch(error => { console.error(error); process.exitCode = 1; });
