const { before, after } = require('node:test');
const { chromium } = require('playwright');
const server = require('../server.js');

let browser;

before(async () => {
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  browser = await chromium.launch();
});

after(async () => {
  await browser.close();
  server.close();
});

exports.open = async (week) => {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto(`http://127.0.0.1:${server.address().port}/#${week}`);
  return page;
};
