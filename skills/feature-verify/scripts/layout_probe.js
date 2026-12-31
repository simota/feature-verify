// What a screenshot shows, as text: evaluate this expression in the page right after taking PICTURE and write
// the result as JSON to PICTURE.layout.json beside it (reference/visual-evidence.md). It reads the page only.
(() => {
  const LIMIT = 3000, clean = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 300);
  const CONTROLS = new Set(['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON', 'IMG', 'SVG', 'CANVAS', 'VIDEO']);
  const elements = [];
  let heading = '', truncated = false;
  const own = e => clean([...e.childNodes].filter(n => n.nodeType === 3).map(n => n.nodeValue).join(' '));
  const column = e => {
    const cell = e.closest('td,th'), row = cell && cell.closest('tr'), table = row && row.closest('table');
    if (!table || !table.rows.length) return {};
    const head = table.rows[0].cells[cell.cellIndex], name = row.cells[0];
    return { ...(row !== table.rows[0] && head && head.tagName === 'TH' ? { column: clean(head.textContent) } : {}),
             ...(name && name !== cell ? { row: clean(name.textContent) } : {}) };
  };
  const label = e => clean(e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].textContent)
    || (e.previousElementSibling && e.previousElementSibling.tagName === 'LABEL' && e.previousElementSibling.textContent)
    || e.getAttribute('placeholder') || e.getAttribute('alt') || e.getAttribute('title') || '');
  for (const e of document.body.querySelectorAll('*')) {
    const tag = e.tagName.toUpperCase(), control = CONTROLS.has(tag);
    if (e.parentElement.closest('svg,select,script,style,noscript') || ['SCRIPT', 'STYLE', 'NOSCRIPT'].includes(tag)) continue;
    let text = own(e);
    // A password's length and content stay out of the record; every other value is already in the picture.
    if (tag === 'INPUT' && ['checkbox', 'radio'].includes(e.type)) text = e.checked ? '☑' : '☐';
    else if ((tag === 'INPUT' && e.type !== 'password') || tag === 'TEXTAREA') text = clean(e.value);
    else if (tag === 'SELECT') text = clean(e.selectedOptions[0] && e.selectedOptions[0].textContent);
    else if (tag === 'BUTTON') text = clean(e.textContent);
    if (!text && !control) continue;
    let box = e.getBoundingClientRect();
    const style = getComputedStyle(e);
    if (box.width < 1 || box.height < 1 || style.visibility === 'hidden' || Number(style.opacity) === 0) continue;
    if (!control && !/^inline/.test(style.display)) {
      // The text's own extent, not its block's: a short line in a wide paragraph is a short line.
      const range = document.createRange(), rects = [];
      for (const n of e.childNodes) if (n.nodeType === 3 && n.nodeValue.trim()) { range.selectNodeContents(n); rects.push(...range.getClientRects()); }
      if (rects.length) {
        const x = Math.min(...rects.map(r => r.left)), y = Math.min(...rects.map(r => r.top));
        box = { x, y, width: Math.max(...rects.map(r => r.right)) - x, height: Math.max(...rects.map(r => r.bottom)) - y };
      }
    }
    if (/^H[1-6]$|^LEGEND$/.test(tag)) heading = clean(e.textContent);
    if (elements.length >= LIMIT) { truncated = true; break; }
    elements.push({ tag: tag.toLowerCase(), text, box: [box.x + scrollX, box.y + scrollY, box.width, box.height].map(Math.round),
      ...(e.id ? { id: e.id } : {}), ...(heading ? { heading } : {}), ...column(e), ...(control && label(e) ? { label: label(e) } : {}),
      ...(e.disabled ? { disabled: true } : {}),
      style: [style.color, style.backgroundColor, style.fontSize, style.fontWeight, style.textDecorationLine].join(' ') });
  }
  const media = q => matchMedia(q).matches;
  return { format: 'feature-verify-layout/1', title: clean(document.title), path: location.pathname, truncated, elements,
    conditions: { viewport: `${innerWidth}×${innerHeight}`, pixel_ratio: devicePixelRatio, language: navigator.language,
      time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone, theme: media('(prefers-color-scheme: dark)') ? 'dark' : 'light',
      motion: media('(prefers-reduced-motion: reduce)') ? 'reduced' : 'normal', fonts: document.fonts.status,
      browser: (navigator.userAgent.match(/(?:Firefox|Edg|Chrome|Version)\/[\d.]+/) || [''])[0] },
    scroll: [Math.round(scrollX), Math.round(scrollY)],
    page: [document.documentElement.scrollWidth, document.documentElement.scrollHeight] };
})()
