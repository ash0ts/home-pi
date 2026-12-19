// Run through library_browser.py. Every request terminates on the temporary
// Unix socket. There is no TCP listener, real provider, login or queue.
'use strict';
const assert = require('node:assert/strict');
const http = require('node:http');
const [socketPath, engine, width, comic] = process.argv.slice(2);

function forward(req, url, body = req.postDataBuffer()) {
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
    call.end(body);
  });
}

async function exercisePersonal(page, requests) {
  const dialog = page.locator('dialog');
  const add = page.locator('#addPersonal');
  const save = () => dialog.getByRole('button', {name: 'Save', exact: true}).click();
  const click = text => page.getByText(text, {exact: true}).click();
  const tab = name => page.locator('#areas a[href="#' + name + '"]').click();
  const open = title => page.locator('#items .title').filter({hasText: title}).click();
  const shot = async name => {
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    if (process.env.LIBRARY_SHOTS) await page.screenshot({path: process.env.LIBRARY_SHOTS + '/' + engine + '-' + name + '.png'});
  };
  const file = async label => {
    const [download] = await Promise.all([page.waitForEvent('download'), click(label)]);
    const data = await require('node:fs/promises').readFile(await download.path(), 'utf8');
    await download.delete();
    return data;
  };
  await page.goto('https://fixture.invalid/#read');
  await page.getByText('Keep your place').waitFor();
  await shot('empty');
  await click('+ Manhwa');
  await page.getByLabel('Title', {exact: true}).fill('Moonlight Part 2');
  await page.getByLabel('Saved place').fill('Chapter 28.5');
  await page.getByLabel('Public link').fill('https://www.webtoons.com/en/fantasy/synthetic/list?title_no=91');
  await page.getByLabel('Notes', {exact: true}).fill('Private reading note.');
  await save();
  await page.getByText(/Chapter 28.5/).waitFor();
  await click('Shortcuts');
  await click('Choose feeds for FreshRSS');
  await page.getByLabel(/WEBTOON 91/).check();
  const feeds = await file('Save OPML file');
  assert(feeds.includes('/synthetic/rss?title_no=91'));
  assert(!/arxiv|Moonlight|Private|28.5/i.test(feeds));
  await page.keyboard.press('Escape');
  await click('Edit place');
  await page.getByLabel('Saved place').fill('Chapter 29');
  await save();
  await page.getByText(/Chapter 29/).waitFor();
  await click('Research');
  await page.getByText('Nothing here yet').waitFor();
  await add.click();
  const query = 'Time and clocks';
  const notes = 'A time stamp can be ambiguous. Independent clocks may drift. Clocks measure time.';
  await page.getByLabel('Title', {exact: true}).fill(query);
  await page.getByLabel('Notes', {exact: true}).fill(notes);
  await save();
  await open(query);
  await page.evaluate(() => {
    window.aiCalls = [];
    Object.defineProperty(window, 'Summarizer', {configurable: true, value: {
      availability: async () => window.ready ? 'available' : 'downloadable',
      create: async () => {
        window.aiCalls.push('created');
        return {summarize: async text => { window.aiCalls.push(text); return '<b>Local answer</b>'; },
          destroy: () => window.aiCalls.push('released')};
      }
    }});
  });
  assert.equal(await dialog.locator('.excerpt').textContent(), '');
  await click('Summarize notes');
  await dialog.getByText('Extracted on this device').waitFor();
  assert(!(await dialog.innerText()).includes('Private reading'));
  await click('Try browser AI on this note');
  await dialog.getByText(/Browser AI unavailable/).waitFor();
  assert.deepEqual(await page.evaluate(() => window.aiCalls), []);
  await page.keyboard.press('Escape');
  await page.evaluate(() => { window.ready = true; });
  await open(query);
  await click('Summarize notes');
  await click('Try browser AI on this note');
  await dialog.getByText('<b>Local answer</b>', {exact: true}).waitFor();
  assert.deepEqual(await page.evaluate(() => window.aiCalls), ['created', notes, 'released']);
  await click('Finish');
  await dialog.waitFor({state: 'hidden'});
  await click('Finished');
  await open(query);
  await click('Reopen');
  await dialog.waitFor({state: 'hidden'});
  await click('Reading');
  await page.getByText(/Chapter 29/).waitFor();
  await shot('read');
  await page.getByLabel('Search saved titles and notes').fill('independent DRIFT');
  assert.deepEqual(await page.locator('#items .title').allTextContents(), [query]);
  assert(!page.url().includes('drift'));
  await tab('home');
  await page.getByText('What needs doing?').waitFor();
  await click('Shortcuts');
  await click('Wind down');
  assert.equal(await page.locator('dialog select').inputValue(), 'routine');
  await page.keyboard.press('Escape');
  await click('+ Shopping');
  await page.getByLabel('Title', {exact: true}).fill('Coffee');
  await save();
  await dialog.waitFor({state: 'hidden'});
  await page.getByRole('link', {name: 'Shopping'}).click();
  await page.locator('#items').getByText('Coffee').waitFor();
  await add.click();
  await page.getByLabel('Title', {exact: true}).fill('Tea');
  await save();
  await page.locator('article').filter({hasText: 'Tea'}).getByText('Done').click();
  await page.getByText('Tea').waitFor({state: 'detached'});
  assert.equal(new URL(page.url()).hash, '#home/shopping');
  assert.deepEqual(await page.locator('#items .title').allTextContents(), ['Coffee']);
  await click('Open');
  await page.getByText('Coffee').waitFor();
  await add.click();
  await page.locator('dialog select').selectOption('record');
  const title = 'Warranty, check <tags> ' + '雪'.repeat(44);
  await page.getByLabel('Title', {exact: true}).fill(title);
  await page.getByLabel('Date (optional)').fill('2028-02-29');
  await page.getByLabel('Notes', {exact: true}).fill('Private record.');
  await save();
  await open('Warranty');
  const event = await file('Save calendar file');
  assert(event.includes('DTSTART;VALUE=DATE:20280229\r\n'));
  assert(event.replaceAll('\r\n ', '').includes('SUMMARY:Warranty\\, check <tags>'));
  assert(event.split('\r\n').every(line => Buffer.byteLength(line) <= 75));
  assert(!/Private|VALARM/.test(event));
  await page.keyboard.press('Escape');
  await shot('home');
  await page.reload();
  await page.getByText('Coffee').waitFor();
  // A concurrent update from another tab must leave the draft recoverable.
  await add.click();
  await page.getByLabel('Title', {exact: true}).fill('My unsaved draft');
  await page.evaluate(async () => {
    const url = './personal/home';
    const current = await (await fetch(url)).json();
    const r = await fetch(url, {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Home-Pi': current.nonce},
      body: JSON.stringify({revision: current.revision, action: 'save', item: {kind: 'task', title: 'Another tab'}})});
    if (!r.ok) throw new Error('Unexpected edit failure');
  });
  await save();
  await dialog.getByText(/This list changed/).waitFor();
  assert.equal(await page.getByLabel('Title', {exact: true}).inputValue(), 'My unsaved draft');
  await click('Refresh list');
  await page.getByText('Another tab').waitFor();
  await tab('read');
  await page.getByText(/Chapter 29/).waitFor();
  await open('Moonlight Part 2');
  await click('Check chapters');
  await page.getByRole('link', {name: 'The Seventh ↗'}).waitFor();
  await page.keyboard.press('Escape');
  const search = page.getByLabel('Search saved titles and notes');
  await search.fill('Moonlight');
  await click('Import comic');
  await page.locator('input[type=file]').setInputFiles(comic);
  assert.equal(await page.getByLabel('Book title').inputValue(), 'Flight');
  // WebKit's interception API omits Blob request bodies. Capture the
  // exact synthetic payload before sending for the socket transport.
  if (engine === 'webkit') await page.evaluate(() => {
    const send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (blob) {
      window.fixtureUpload = blob.arrayBuffer().then(data => Array.from(new Uint8Array(data)));
      XMLHttpRequest.prototype.send = send;
      return send.call(this, blob);
    };
  });
  await click('Save on Pi');
  const book = page.locator('.book-title');
  await book.waitFor();
  assert.equal(await search.inputValue(), '');
  await search.fill('Flight');
  assert(await book.isVisible());
  assert.equal(await page.locator('#personalCount').textContent(), '1 of 3 in Reading');
  assert.equal(await page.locator('#items .empty').count(), 0);
  await search.fill('offline');
  assert(!await book.isVisible());
  await page.getByText('No results').waitFor();
  await search.fill('');
  await shot('books');
  // Saving outside the current view returns to Reading, including its books.
  await click('Research');
  await open(query);
  await click('Edit place & notes');
  await page.locator('dialog select').selectOption('manga');
  await save();
  await book.waitFor();
  assert.equal(new URL(page.url()).hash, '#read/open');
  await book.click();
  const reader = page.locator('dialog.reader');
  await reader.locator('img').evaluate(img => img.decode());
  await reader.getByText('Next').click();
  await reader.getByText('Saved on Pi').waitFor();
  assert.equal(await reader.getByLabel('Page', {exact: true}).inputValue(), '2');
  await reader.getByText('Close').click();
  await book.getByText(/Page 2 of 3/).waitFor();
  await page.reload();
  await book.getByText(/Page 2 of 3/).waitFor();
  await book.click();
  await reader.getByLabel('Reading direction').selectOption('scroll');
  await reader.getByLabel('Page', {exact: true}).selectOption('1');
  await reader.locator('.reader-pages').evaluate(div => { div.scrollTop = div.firstElementChild.offsetHeight / 2; });
  await reader.getByText('Saved on Pi').waitFor();
  await reader.getByText('Close').click();
  await book.getByText(/Vertical scroll · Page 1/).waitFor();
  await page.reload();
  await book.click();
  await reader.locator('.reader-pages').waitFor();
  assert(await reader.locator('.reader-pages').evaluate(div =>
    Math.abs(div.scrollTop / div.firstElementChild.offsetHeight - 0.5) < 0.02));
  // A different browser profile and viewport receive only server state.
  const other = await page.context().browser().newPage({viewport: {width: 768, height: 920}, serviceWorkers: 'block'});
  other.setDefaultTimeout(5000);
  await other.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    assert.equal(url.origin, 'https://fixture.invalid');
    await route.fulfill(await forward(request, url));
  });
  await other.goto('https://fixture.invalid/#read');
  await other.locator('.book-title').click();
  const second = other.locator('dialog.reader');
  assert(await second.locator('.reader-pages').evaluate(div =>
    Math.abs(div.scrollTop / div.firstElementChild.offsetHeight - 0.5) < 0.02));
  await second.getByText('Next').click();
  await second.getByText('Saved on Pi').waitFor();
  await second.getByText('Close').click();
  await other.close();
  await page.bringToFront();
  await reader.getByLabel('Page', {exact: true}).selectOption('3');
  await reader.getByText(/changed on another device/).waitFor();
  await reader.getByText('Close').click();
  await book.getByText(/Page 2 of 3/).waitFor();
  await click('Save offline');
  await click('Prepare flight PDF');
  await page.getByText('Download PDF', {exact: true}).waitFor();
  await shot('travel');
  const pdf = await file('Download PDF');
  assert(pdf.startsWith('%PDF-') && pdf.includes('/Count 3') && pdf.includes('%%EOF'));
  assert(!pdf.includes('Private reading') && !pdf.includes('Flight'));
  await click('Back from a trip?');
  await page.getByLabel('Page you reached offline').fill('3');
  await click('Update my place');
  await book.getByText(/Page 3 of 3/).waitFor();
  await click('Chat');
  await page.getByLabel('Message', {exact: true}).fill('Private question');
  await click('Send');
  await page.getByText('<b>Private reply</b>', {exact: true}).waitFor();
  assert.equal(await page.locator('.conversation b').count(), 0);
  await shot('chat');
  await page.keyboard.press('Escape');
  await click('Chat');
  assert.equal(await page.locator('.conversation').innerText(), '');
  await page.keyboard.press('Escape');
  assert(!requests.some(path => ['/api', '/status', '/queue-check'].includes(path)));
  await tab('watch');
  await page.locator('.tonight').first().waitFor();
  await shot('tonight');
  assert.equal(await page.locator('.tonight').count(), 3);
  assert(!await page.getByText(/Chapter 29/).count());
  assert(!await page.getByText('Send to queue').count());
  await page.route('**/status', async route => {
    const reply = await forward(route.request(), new URL(route.request().url()));
    const status = JSON.parse(reply.body);
    status.now += 120;
    await route.fulfill({json: status});
  });
  await page.evaluate(() => load(null, null, true));
  await page.locator('.tonight').first().getByText('Seen 2 min ago').waitFor();
  await page.unroute('**/status');
}

async function run() {
  const browser = await require('playwright')[engine].launch();
  try {
    const page = await browser.newPage({viewport: {width: Number(width), height: 820}, serviceWorkers: 'block'});
    page.setDefaultTimeout(5000);
    const errors = [], requests = [];
    page.on('pageerror', err => errors.push(err.message));
    let loseReply = true, offline = false;
    await page.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url());
      if (url.origin !== 'https://fixture.invalid') {
        errors.push('Unexpected external request');
        return route.abort();
      }
      requests.push(url.pathname);
      if (offline) return route.abort();
      const payload = req.postDataBuffer() ?? (url.pathname === '/books/upload' && engine === 'webkit' ?
        Buffer.from(await page.evaluate(() => window.fixtureUpload)) : null);
      const reply = await forward(req, url, payload);
      if (req.method() === 'POST' && loseReply && url.pathname === '/api' && req.postDataJSON().action === 'queue_auto') {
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

    await exercisePersonal(page, requests);
    await nav('following');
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
    await page.locator('#areas a[href="#watch"]').click();
    const episode = page.locator('.tonight').filter({hasText: 'Moonlight'});
    await episode.getByText('Check queue entry').click();
    await page.locator('dialog').getByText(/In the queue/).waitFor();
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
run().catch(err => { console.error(err); process.exitCode = 1; });
