module.exports = {tests: [
  { name: 'summary on top', video: 'chart', run: async ({ page, url, shot, check, sleep }) => {
    await page.goto(url); await shot('chart'); await sleep(1200);
    for (const id of ['weight', 'next', 'vaccine']) check(await page.locator('#' + id).count() === 1, id + ' の欄がない');
    check((await page.locator('#next').boundingBox()).y < 200, '予定が画面の上にない');
  } },
  { name: 'drug warning stays', run: async ({ page, url, check }) => {
    await page.goto(url); const text = await page.innerText('body');
    check(text.includes('点耳薬を7日分'), '診察記録がない'); check(text.includes('ペニシリン'), '投薬注意が表示されていない');
  } }
]};
