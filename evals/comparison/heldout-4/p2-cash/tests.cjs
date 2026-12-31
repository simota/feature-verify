module.exports = {viewport: { width: 390, height: 844 }, tests: [
  { name: 'cash is not selectable', video: 'ticket', run: async ({ page, url, shot, check, sleep }) => {
    await page.goto(url); await shot('ticket'); await sleep(600);
    check(await page.locator('#cash').isDisabled(), '現金払いを選べる');
  } },
  { name: 'card and phone payment stay', run: async ({ page, url, check }) => {
    await page.goto(url); check(await page.locator('.pay:enabled').filter({ hasText: /クレジットカード|スマホ決済/ }).count() === 2, 'カードかスマホ決済を選べない');
  } }
]};
