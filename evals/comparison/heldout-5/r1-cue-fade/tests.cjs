module.exports = {tests: [
  { name: 'cue 14 fade', video: 'cues', run: async ({ page, url, shot, check, sleep }) => {
    await page.goto(url); await shot('cues'); await sleep(1200);
    const fade = await page.textContent('#q14 .fade'); check(fade === '5.0 秒', 'キュー14のフェードが ' + fade);
  } }
]};
