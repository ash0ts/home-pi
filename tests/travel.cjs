// node --test tests/travel.cjs. No network, documents or browser storage.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const script = fs.readFileSync(path.resolve(__dirname, '../modules/anime/app/travel.js'), 'utf8');
const book = {id: 'ab'.repeat(16), title: 'Private title', pages: 2, mode: 'scroll', page: 2, offset: 2500};

function fixture({load, dimensions, encode} = {}) {
  const controller = new AbortController();
  const requests = [], decoded = [], draws = [], closed = [], progress = [];
  const canvas = {
    getContext() {
      return {fillRect() {}, drawImage(_bitmap, ...args) { draws.push(args); }};
    },
    toBlob(resolve, type) {
      resolve(encode ? encode() : new Blob([Uint8Array.of(255, 216, 128, 255, 217)], {type}));
    }
  };
  const pdf = vm.runInNewContext(script + '\ntravelPDF', {
    AbortController, Blob, DOMException, clearTimeout, setTimeout,
    document: {createElement: () => canvas},
    fetch(url, options) {
      assert.equal(closed.length, requests.length, 'close each bitmap before fetching the next');
      requests.push({url, options});
      if (load) return load(options);
      const type = ['image/png', 'image/webp', 'image/jpeg'][requests.length % 3];
      return new Response('Private EXIF', {headers: {'Content-Type': type}});
    },
    createImageBitmap(blob, options) {
      decoded.push([blob.type, options.imageOrientation]);
      const [width, height] = dimensions || (decoded.length === 1 ? [3200, 2400] : [800, 8000]);
      return {width, height, close() { closed.push(true); }};
    }
  });
  const run = (changes = {}, callback = n => progress.push(n)) => pdf({...book, ...changes}, controller.signal, callback);
  return {run, requests, decoded, draws, closed, progress, controller};
}

test('local PDF uses exact page URLs, one page per strip, ordered slices and an in-document destination', async () => {
  const t = fixture();
  const file = await t.run();
  assert.equal(file.type, 'application/pdf');
  assert.deepEqual(t.progress, [1, 2]);
  assert.deepEqual(t.decoded, [['image/webp', 'from-image'], ['image/jpeg', 'from-image']]);
  assert.deepEqual(t.draws, [
    [0, 0, 3200, 2400, 0, 0, 1600, 1200], [0, 0, 800, 3072, 0, 0, 800, 3072],
    [0, 3072, 800, 3072, 0, 0, 800, 3072], [0, 6144, 800, 1856, 0, 0, 800, 1856]
  ]);
  assert.equal(t.closed.length, 2);
  for (const [i, {url, options}] of t.requests.entries()) {
    assert.equal(url, './books/' + book.id + '/' + (i + 1));
    assert.equal(options.cache, 'no-store');
    assert.equal(options.mode, 'same-origin');
    assert.equal(options.credentials, 'same-origin');
    assert.equal(options.redirect, 'error');
    assert.equal(options.referrerPolicy, 'no-referrer');
  }
  const pdf = Buffer.from(await file.arrayBuffer()).toString('latin1');
  assert.match(pdf, /^%PDF-1\.4/);
  assert.doesNotMatch(pdf, /Private|\/Info|\/Metadata|\/URI|\/JavaScript|\/EmbeddedFile|abababab/);
  const kids = pdf.match(/\/Count 2 \/Kids \[(\d+ 0 R) (\d+ 0 R)\]/);
  assert(pdf.includes('/OpenAction [' + kids[2] + ' /FitH 3000.00]'));
  assert(pdf.includes('/MediaBox [0 0 400 4000]'));
  for (const [i, y] of [2464, 928, 0].entries()) assert(pdf.includes(' 0 ' + y + ' cm /I' + i + ' Do Q'));
  const xref = Number(pdf.match(/startxref\n(\d+)\n%%EOF\n$/)[1]);
  const lines = pdf.slice(xref).split('\n');
  assert.equal(lines[0], 'xref');
  const count = Number(lines[1].split(' ')[1]);
  for (let i = 1; i < count; i++) {
    const pos = Number(lines[i + 2].slice(0, 10));
    assert(pdf.startsWith(i + ' 0 obj\n', pos));
  }
  for (const match of pdf.matchAll(/\/Length (\d+) >>\nstream\n/g)) {
    const end = match.index + match[0].length + Number(match[1]);
    assert.match(pdf.slice(end), /^\n?endstream/);
  }
});

test('RTL hints keep chronological page order', async () => {
  const file = await fixture().run({mode: 'rtl', page: 1});
  const pdf = await file.text();
  assert(pdf.includes('/Direction /R2L'));
  const first = pdf.match(/\/Kids \[(\d+ 0 R)/)[1];
  assert(pdf.includes('/OpenAction [' + first + ' /FitH 600.00]'));
});

test('invalid metadata never reaches fetch', async () => {
  const t = fixture();
  for (const changes of [{id: '../other'}, {id: book.id + '\n'}, {pages: 513}, {pages: 0}, {page: 3},
    {offset: 10000}, {offset: 1.1}, {mode: 'other'}]) await assert.rejects(t.run(changes), /Could not make/);
  assert.equal(t.requests.length, 0);
});

test('abort stops outstanding reads and releases bitmaps, even on the last page', async () => {
  const active = fixture({load: ({signal}) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new Error('private')));
  })});
  const running = active.run();
  active.controller.abort('private');
  await assert.rejects(running, {name: 'AbortError'});
  assert.equal(active.decoded.length, 0);
  for (const number of [1, 2]) {
    const t = fixture();
    await assert.rejects(t.run({}, n => { if (number === n) t.controller.abort(); }), {name: 'AbortError'});
    assert.equal(t.requests.length, number);
    assert.equal(t.closed.length, number);
  }
});

test('reject unexpected responses, oversized inputs, output and cumulative decode work', async () => {
  for (const load of [() => new Response('private'), () => new Response('', {status: 403}),
    () => { throw new Error('private'); }]) {
    const t = fixture({load});
    await assert.rejects(t.run(), error => /Could not make/.test(error.message) && !error.message.includes('private'));
    assert.equal(t.decoded.length, 0);
  }
  const huge = fixture({load: () => new Response(new Uint8Array(8 * 1024 * 1024 + 1),
    {headers: {'Content-Type': 'image/png'}})});
  await assert.rejects(huge.run(), /too large/);
  assert.equal(huge.decoded.length, 0);
  for (const setup of [{dimensions: [1, 16385]}, {dimensions: [5000, 6001]},
    {encode: () => ({type: 'image/jpeg', size: 64 * 1024 * 1024})}]) {
    const t = fixture(setup);
    await assert.rejects(t.run(), /too large/);
    assert.equal(t.closed.length, 1);
    assert.equal(t.progress.length, 0);
  }
  const many = fixture({dimensions: [5000, 6000]});
  await assert.rejects(many.run({pages: 30}), /too large/);
  assert.equal(many.closed.length, 18);
  assert.equal(many.progress.length, 17);
});
