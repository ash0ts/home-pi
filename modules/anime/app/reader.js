'use strict';

const readerUI = (() => {
  const labels = {rtl: 'Right to left', scroll: 'Vertical scroll', ltr: 'Left to right'};
  let generation = 0, active = false, shelf, screen;
  const path = book => './books/' + book.id + '/';
  document.addEventListener('visibilitychange', () => {
    if (active && !document.hidden && !dialog.open && !screen?.open && !writing) visit();
  });

  function direction(mode) {
    const select = el('select');
    select.setAttribute('aria-label', 'Reading direction');
    for (const [key, title] of Object.entries(labels)) select.add(new Option(title, key));
    select.value = mode;
    return select;
  }

  async function post(change, nonce) {
    let result;
    try {
      result = await readJSON('./books', {method: 'POST', keepalive: true,
        headers: {'Content-Type': 'application/json', 'X-Home-Pi': nonce}, body: JSON.stringify(change)});
    } catch {
      throw new Error('Connection lost. Reopen Read to check what saved.');
    }
    if (!result.ok) throw new Error(result.data.error || 'Refresh Read and try again.');
    return result.data;
  }

  function leave() {
    ++generation;
    active = false;
    shelf = null;
    if (screen?.open) screen.close();
    $('#books').hidden = true;
    $('#books').replaceChildren();
  }

  async function visit() {
    active = true;
    const ticket = ++generation;
    const root = $('#books');
    root.hidden = false;
    try {
      const {ok, data} = await readJSON('./books');
      if (ticket !== generation) return;
      if (!ok) throw new Error();
      shelf = data;
      if (data.books.length) $('#personalTools').hidden = false;
      const heading = el('div', null, 'book-heading');
      heading.append(el('h3', data.books.length ? 'On your Pi' : 'Read your own comics'),
        button('Import comic', upload, 'secondary'));
      root.replaceChildren(heading);
      if (!data.books.length) root.append(el('p', 'Keep a CBZ on your Pi. Save a PDF to take on a flight.', 'muted'));
      for (const book of data.books) {
        const row = el('article', null, 'book');
        const read = button('', () => open(book), 'book-title');
        read.setAttribute('aria-label', 'Read ' + book.title + ' from page ' + book.page);
        read.append(el('strong', book.title), el('span', labels[book.mode] + ' · Page ' + book.page + ' of ' + book.pages));
        const progress = Object.assign(el('progress'), {max: book.pages, value: book.page});
        progress.setAttribute('aria-label', 'Reading progress');
        read.append(progress);
        row.append(read, button('Save offline', () => manage(book), 'secondary'));
        root.append(row);
      }
      filter($('#findPersonal').value);
    } catch {
      if (ticket === generation) root.replaceChildren('Books unavailable. ', button('Try again', visit, 'secondary'));
    }
  }

  function filter(value) {
    const terms = value.normalize('NFKC').trim().toLowerCase().split(/\s+/);
    for (const row of document.querySelectorAll('#books .book')) {
      const text = row.textContent.normalize('NFKC').toLowerCase();
      row.hidden = !terms.every(term => text.includes(term));
    }
  }

  function upload() {
    const form = el('form');
    const source = field(form, 'Comic from this device', 'comic', '', {type: 'file', required: true, accept: '.cbz,.zip'});
    const title = field(form, 'Book title', 'book', '', {required: true, maxLength: 140});
    const mode = direction('rtl');
    const label = el('label', 'Reading direction');
    label.append(mode);
    const help = el('small', 'Choose a CBZ or ZIP you can keep. Up to 96 MiB and 512 numbered JPG, PNG or WebP pages. Use vertical scroll for long strips.', 'muted');
    const status = el('p');
    status.setAttribute('role', 'status');
    form.append(label, help, status);
    source.onchange = () => {
      title.value = (source.files[0]?.name || '').replace(/\.(zip|cbz)$/i, '').slice(0, 140);
    };
    submit(form, 'Save on Pi', () => {
      const file = source.files[0];
      if (!file?.size || file.size > 96 * 1024 * 1024) return showError('Choose a CBZ or ZIP up to 96 MiB.');
      const prefix = new Uint8Array(2048).fill(32);
      prefix.set(new TextEncoder().encode(JSON.stringify({title: title.value.trim(), mode: mode.value})));
      const request = new XMLHttpRequest();
      request.open('POST', './books/upload');
      request.setRequestHeader('X-Home-Pi', shelf.nonce);
      request.timeout = 240000;
      request.responseType = 'json';
      request.upload.onprogress = e => {
        if (e.lengthComputable) status.textContent = e.loaded < e.total ?
          'Uploading ' + Math.floor(100 * e.loaded / e.total) + '%' : 'Checking pages on the Pi…';
      };
      const abort = () => request.abort();
      dialog.addEventListener('close', abort, {once: true});
      request.onloadend = async () => {
        dialog.removeEventListener('close', abort);
        if (!form.isConnected || !dialog.open) return;
        if (request.status === 200 && request.response?.id) {
          dialog.close();
          await visit();
          if (active && !dialog.open) note('Saved on the Pi. Tap the title to read.');
        } else {
          status.textContent = '';
          for (const control of form.elements) control.disabled = false;
          showError(request.response?.error || 'Upload unconfirmed. Reopen Read and check before retrying.');
        }
      };
      $('#formError').textContent = '';
      for (const control of form.elements) control.disabled = true;
      status.textContent = 'Uploading…';
      request.send(new Blob([prefix, file], {type: 'application/octet-stream'}));
    });
    openDialog('Import comic', form);
  }

  function manage(book) {
    const status = el('div');
    status.setAttribute('role', 'status');
    const controller = new AbortController();
    let url;
    dialog.addEventListener('close', () => {
      controller.abort();
      if (url) setTimeout(() => URL.revokeObjectURL(url), 30000);
    }, {once: true});
    const archive = el('a', 'Download original CBZ', 'ready');
    archive.href = path(book) + 'download';
    archive.download = 'comic-' + book.id.slice(0, 8) + '.cbz';
    const remove = button('Remove from Pi', async () => {
      if (!confirm('Remove this copy and its saved page from the Pi? Other downloads and backups stay as they are.')) return;
      remove.disabled = true;
      try {
        await post({id: book.id, action: 'remove', revision: book.revision}, shelf.nonce);
        if (remove.isConnected) dialog.close();
        if (active) visit();
      } catch (error) {
        if (remove.isConnected) showError(error.message);
      }
    }, 'danger');
    const prepare = button('Prepare flight PDF', async () => {
      prepare.disabled = remove.disabled = true;
      status.textContent = 'Preparing on this device…';
      try {
        const blob = await travelPDF(book, controller.signal, n => {
          status.textContent = 'Preparing page ' + n + ' of ' + book.pages;
        });
        if (controller.signal.aborted) return;
        url = URL.createObjectURL(blob);
        const link = el('a', 'Download PDF', 'ready');
        link.href = url;
        const title = Array.from(book.title.replace(/[^\p{L}\p{N} _-]/gu, '').trim()).slice(0, 50).join('');
        link.download = (title || 'Comic') + ' - ' + book.id.slice(0, 6) + '.pdf';
        status.replaceChildren(link, el('small', 'Save to local Files. Open it in airplane mode before leaving.'));
        prepare.remove();
      } catch (error) {
        if (!controller.signal.aborted) status.textContent = error.message;
      } finally {
        prepare.disabled = remove.disabled = false;
      }
    }, 'primary');
    const resume = el('details');
    const form = el('form');
    const page = field(form, 'Page you reached offline', 'page', book.page,
      {type: 'number', required: true, inputMode: 'numeric', min: 1, max: book.pages});
    submit(form, 'Update my place', async () => {
      const number = page.valueAsNumber;
      if (remove.disabled) return;
      prepare.disabled = remove.disabled = true;
      try {
        await post({action: 'progress', id: book.id, revision: book.revision,
          mode: book.mode, page: number, offset: 0}, shelf.nonce);
        if (form.isConnected) dialog.close();
        if (active) visit();
      } catch (error) {
        if (form.isConnected) showError(error.message);
      } finally {
        prepare.disabled = remove.disabled = false;
      }
    });
    resume.append(el('summary', 'Back from a trip?'), form);
    openDialog(book.title, el('p', 'Page ' + book.page + ' of ' + book.pages + ' · ' + labels[book.mode]),
      el('p', 'Save a copy on this device. Anyone with the file can read it. Offline progress stays in your viewer.'),
      prepare, status, archive, el('small', 'Keep the original for a comic reader. Close to cancel PDF preparation.', 'muted'),
      resume, el('hr'), remove);
  }

  async function open(selected) {
    const ticket = ++generation;
    try {
      // Read the latest revision even after resuming a suspended phone tab.
      const [books, layout] = await Promise.all([readJSON('./books'), readJSON(path(selected) + 'layout')]);
      if (ticket !== generation || dialog.open || screen?.open) return;
      const book = books.data.books?.find(row => row.id === selected.id);
      if (!book || !layout.ok || layout.data.dimensions.length !== book.pages) throw new Error();
      read(book, layout.data.dimensions, books.data.nonce);
    } catch {
      if (ticket === generation) note('Could not open this book. Reopen Read to check your connection.');
    }
  }

  function read(book, dimensions, nonce) {
    const panel = screen = el('dialog', null, 'reader');
    panel.setAttribute('aria-label', book.title);
    const top = el('div', null, 'reader-bar');
    const title = el('strong', book.title);
    const status = el('small', 'Saved on Pi');
    status.setAttribute('role', 'status');
    const close = button('Close', () => panel.close());
    top.append(close, title, status);
    const stage = el('div', null, 'reader-pages');
    stage.tabIndex = 0;
    const bar = el('div', null, 'reader-bar');
    const mode = direction(book.mode);
    const jump = el('select');
    jump.setAttribute('aria-label', 'Page');
    for (let n = 1; n <= book.pages; n++) jump.add(new Option(n + ' / ' + book.pages, n));
    const back = button('Prev', () => go(page - 1));
    const next = button('Next', () => go(page + 1));
    const issue = el('p', null, 'reader-error');
    issue.setAttribute('role', 'alert');
    panel.append(top, issue, stage, bar);
    document.body.append(panel);
    panel.showModal();

    let page = book.page, offset = book.offset, timeout, saving, failure, touch;
    const dirty = () => book.page !== page || mode.value !== book.mode || book.offset !== offset;
    function save() {
      clearTimeout(timeout);
      if (saving || failure || !dirty()) return saving;
      saving = (async () => {
        while (dirty()) {
          status.textContent = 'Saving…';
          Object.assign(book, await post({action: 'progress', id: book.id, revision: book.revision,
            page, offset, mode: mode.value}, nonce));
        }
        status.textContent = 'Saved on Pi';
      })().catch(error => {
        failure = error.message;
        status.textContent = 'Unsaved';
        issue.textContent = failure;
      }).finally(() => { saving = null; });
      return saving;
    }
    function position(n, fraction) {
      page = n;
      offset = fraction;
      jump.value = String(n);
      back.disabled = n === 1;
      next.disabled = n === book.pages;
      clearTimeout(timeout);
      if (!failure && dirty()) {
        status.textContent = 'Saving…';
        timeout = setTimeout(save, 600);
      } else if (!failure && !saving) status.textContent = 'Saved on Pi';
    }
    function image(n) {
      const img = el('img');
      [img.width, img.height] = dimensions[n - 1];
      img.alt = 'Page ' + n;
      img.loading = mode.value === 'scroll' ? 'lazy' : 'eager';
      img.onerror = () => {
        if (img.isConnected) issue.textContent = 'Page ' + n + ' unavailable. Check the file or reopen when connected.';
      };
      img.src = path(book) + n;
      return img;
    }
    function go(n, fraction = 0) {
      if (!(n >= 1 && n <= book.pages)) return;
      position(n, fraction);
      if (mode.value === 'scroll') {
        const target = stage.children[n - 1];
        stage.scrollTop = target.offsetTop + target.offsetHeight * fraction / 10000;
      } else {
        stage.replaceChildren(image(n));
        stage.scrollTop = 0;
      }
    }
    function draw() {
      bar.replaceChildren(...(mode.value === 'rtl' ? [next, jump, mode, back] : [back, jump, mode, next]));
      const vertical = mode.value === 'scroll';
      stage.classList.toggle('strip', vertical);
      if (vertical) stage.replaceChildren(...dimensions.map((_, i) => image(i + 1)));
      go(page, vertical ? offset : 0);
    }
    stage.onscroll = () => {
      if (mode.value !== 'scroll' || !panel.open) return;
      const y = Math.max(0, stage.scrollTop);
      let index = page - 1;
      while (index && stage.children[index].offsetTop > y) index--;
      while (index + 1 < book.pages && stage.children[index + 1].offsetTop <= y) index++;
      const img = stage.children[index];
      if (img.offsetHeight) position(index + 1, Math.min(9999, Math.round((y - img.offsetTop) * 10000 / img.offsetHeight)));
    };
    mode.onchange = draw;
    jump.onchange = () => go(Number(jump.value));
    const step = sign => go(page + (mode.value === 'rtl' ? -sign : sign));
    panel.onkeydown = event => {
      if (event.target.tagName === 'SELECT' || event.altKey || event.ctrlKey || event.metaKey) return;
      if (event.key === 'ArrowRight') step(1);
      if (event.key === 'ArrowLeft') step(-1);
    };
    stage.ontouchstart = event => { touch = event.touches.length === 1 && event.touches[0]; };
    stage.ontouchend = event => {
      if (!touch || mode.value === 'scroll' || window.visualViewport?.scale > 1) return;
      const end = event.changedTouches[0];
      const dx = end.clientX - touch.clientX;
      if (Math.abs(dx) > Math.max(50, Math.abs(end.clientY - touch.clientY) * 1.5)) step(-Math.sign(dx));
      touch = null;
    };
    const flush = () => { if (document.hidden) save(); };
    document.addEventListener('visibilitychange', flush);
    window.addEventListener('pagehide', save);
    panel.onclose = async () => {
      document.removeEventListener('visibilitychange', flush);
      window.removeEventListener('pagehide', save);
      panel.remove();
      const ticket = generation;
      await save();
      if (!active || ticket !== generation) return;
      if (failure) $('#personalNotice').textContent = 'Page ' + page + ' unsaved. ' + failure;
      visit();
    };
    draw();
    stage.focus();
  }

  return {leave, visit, filter, post, hasBooks: () => Boolean(shelf?.books.length)};
})();
