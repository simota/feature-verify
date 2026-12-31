module.exports = {tests: [
  { name: 'loxoprofen reorder point', video: 'stock', run: async ({ page, url, shot, check, sleep }) => {
    await page.goto(url); await shot('stock'); await sleep(600);
    check((await page.textContent('#lox .pt')) === '500', '発注点が500ではない');
    check((await page.textContent('#lox')).includes('要発注'), '状態が要発注ではない');
  } }
]};
