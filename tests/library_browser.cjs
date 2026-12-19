// Run through library_browser.py. Every request terminates on the temporary
// Unix socket. There is no TCP listener, real provider, login or queue.
'use strict';
const assert = require('node:assert/strict');
const http = require('node:http');
const [socketPath, engine, width] = process.argv.slice(2);

function forward(req, url) {
  return new Promise((resolve, reject) => {
    const headers = {};
    for (const key of ['content-type', 'x-home-pi', 'sec-fetch-site']) {
      if (req.headers()[key]) headers[key] = req.headers()[key];
    }
    const call = http.request({socketPath, path: url.pathname, method: req.method(), headers}, res => {
      const parts = [];
      res.on('data', part => parts.push(part));
      res.on('end', () => resolve({status: res.statusCode, headers: res.headers, body: Buffer.concat(parts)}));
    });
    call.on('error', reject);
    call.setTimeout(4000, () => call.destroy(new Error('Fixture timeout')));
    call.end(req.postDataBuffer());
  });
}

async function run() {
  const browser = await require('playwright')[engine].launch();
  try {
    const page = await browser.newPage({viewport: {width: Number(width), height: 820}, serviceWorkers: 'block'});
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    let loseReply = true, offline = false;
    await page.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url());
      if (url.origin !== 'https://fixture.invalid') {
        errors.push('Unexpected external request');
        return route.abort();
      }
      if (offline) return route.abort();
      const reply = await forward(req, url);
      if (req.method() === 'POST' && loseReply && req.postDataJSON().action === 'queue_auto') {
        loseReply = false;
        offline = true;
        return route.abort();
      }
      await route.fulfill(reply);
    });
    const click = text => page.getByText(text, {exact: true}).click();
    const nav = tab => page.locator('nav a[href="#' + tab + '"]').click();
    const expectTitle = async title => {
      const cards = page.locator('article.sheet h2');
      await cards.first().waitFor();
      assert.deepEqual(await cards.allTextContents(), [title]);
      assert.equal(new URL(page.url()).hash, '#matches/title');
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    };

    await page.goto('https://fixture.invalid/#following');
    await page.locator('.entry').filter({hasText: '2018'}).locator('.review').click();
    await expectTitle('River Test (2018) · S02E04');
    await click('Send to queue');
    await page.getByText('Waiting for queue status').waitFor();
    assert.equal(await page.getByText('Send to queue', {exact: true}).count(), 0);
    offline = false;
    await page.locator('#notice button').click();
    await page.locator('#receipt').getByText(/Look in tv/).waitFor();
    await click('← All matches');
    await page.getByText('River Test (2024)', {exact: true}).waitFor();
    await nav('following');
    await page.locator('.entry').filter({hasText: '2024'}).locator('.review').click();
    await expectTitle('River Test (2024)');
    await click('Send to queue');
    await page.locator('#receipt').getByText(/Look in movie/).waitFor();
    await click('View history →');
    const film = page.locator('article').filter({hasText: 'River Test (2024)'});
    await film.getByText('Mark watched').click();
    await film.getByText('Mark unwatched').waitFor();
    await film.getByText('Save place').click();
    await page.getByLabel('Minutes watched').fill('11');
    await page.locator('dialog').getByText('Save place').click();
    await film.getByText('At 11 min').waitFor();
    await film.getByText('Mark unwatched').waitFor();

    await nav('following');
    await page.locator('.entry').filter({hasText: 'Moonlight'}).locator('.review').click();
    await click('Send to queue');
    await click('Check pending send →');
    await click('Check queue');
    await page.getByText('Moonlight Part 2 · Ep. 1', {exact: true}).waitFor();
    await page.getByText('Check queue', {exact: true}).waitFor({state: 'detached'});
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
run().catch(err => { console.error(err); process.exitCode = 1; });
