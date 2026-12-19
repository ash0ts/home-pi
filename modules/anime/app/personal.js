'use strict';

// Independent lists behind the owner gateway. They never enter a Watch
// snapshot, a queue request or a browser storage key.
const personal = (() => {
  const kinds = {
    read: {manga: 'Manga', manhwa: 'Manhwa', paper: 'Paper', article: 'Article', talk: 'Talk'},
    home: {task: 'Task', shopping: 'Shopping', record: 'Record', routine: 'Routine'}
  };
  const tabs = {
    read: {open: 'Reading', comics: 'Comics', research: 'Research', done: 'Finished'},
    home: {open: 'Open', shopping: 'Shopping', record: 'Records', done: 'Done'}
  };
  let list, view, generation = 0;
  const comic = item => ['manga', 'manhwa'].includes(item.kind);

  function leave() {
    ++generation;
    readerUI.leave();
    list = null;
    $('#items').replaceChildren();
    $('#findPersonal').value = '';
    $('#personalNotice').replaceChildren();
    $('#personalTools').hidden = true;
    $('#personalCount').textContent = '';
  }

  function failure(message) {
    const reload = button('Refresh list', () => {
      if (dialog.open) dialog.close();
      visit(area, view);
    }, 'secondary');
    const box = dialog.open ? $('#formError') : $('#personalNotice');
    box.replaceChildren(message + ' ', reload);
    box.scrollIntoView({block: 'nearest'});
  }

  async function visit(section, tab) {
    leave();
    const id = generation;
    view = Object.hasOwn(tabs[section], tab) ? tab : 'open';
    if (section === 'read' && ['open', 'comics'].includes(view)) readerUI.visit();
    $('#personalHeading').textContent = section === 'read' ? 'Read' : 'Home';
    $('#connections').onclick = shortcuts;
    $('#addPersonal').disabled = true;
    $('#addPersonal').onclick = () => edit();
    $('#findPersonal').oninput = display;
    $('#personalCount').textContent = 'Opening…';
    try {
      const {ok, data} = await readJSON('./personal/' + section);
      if (generation !== id) return;
      if (!ok) throw new Error();
      list = data;
      $('#addPersonal').disabled = false;
      display();
    } catch {
      if (generation !== id) return;
      $('#personalCount').textContent = '';
      failure('Could not open this list. Check your owner login and connection.');
    }
  }

  async function update(change, message, keepView = false) {
    if (writing || !list) return;
    const body = JSON.stringify({...change, revision: list.revision});
    if (new TextEncoder().encode(body).length > 8192) return failure('Shorten the notes or link first.');
    writing = true;
    const controls = [...document.querySelectorAll('#personal button, #connections, dialog button, dialog input, dialog textarea, dialog select')];
    controls.forEach(node => node.disabled = true);
    try {
      const {ok, data} = await readJSON('./personal/' + area, {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-Home-Pi': list.nonce}, body
      });
      if (!ok) return failure(data.error || 'Check your owner login.');
      list = data;
      if (dialog.open) dialog.close();
      $('#personalNotice').replaceChildren();
      if (!keepView && change.action === 'save' && !fits(change.item)) {
        view = change.item.done ? 'done' : 'open';
        history.replaceState(null, '', '#' + area + '/' + view);
        if (area === 'read' && view === 'open' && $('#books').hidden) readerUI.visit();
      }
      if (!keepView) $('#findPersonal').value = '';
      display();
      note(message);
    } catch {
      failure('Save unconfirmed. Refresh before trying again.');
    } finally {
      controls.forEach(node => node.disabled = false);
      finishWrite();
    }
  }

  function fits(item) {
    if (view === 'done') return item.done;
    if (item.done) return false;
    if (view === 'comics') return comic(item);
    if (view === 'research') return !comic(item);
    return view === 'open' || view === item.kind;
  }

  function edit(item = {}) {
    const reading = area === 'read';
    const form = el('form');
    const label = el('label', 'Type');
    const type = el('select');
    for (const [value, name] of Object.entries(kinds[area])) type.add(new Option(name, value));
    type.value = item.kind || ({research: 'paper', shopping: 'shopping', record: 'record'}[view] ||
      (reading ? 'manga' : 'task'));
    label.append(type);
    form.append(label);
    const title = field(form, 'Title', 'title', item.title || '', {required: true, maxLength: 140});
    let place, url, due;
    if (reading) {
      place = field(form, 'Saved place', 'place', item.place || '', {maxLength: 80});
      type.onchange = () => {
        place.placeholder = comic({kind: type.value}) ? 'Chapter 28.5 · page 4' : 'Page 12 or 14 min';
      };
      type.onchange();
      url = field(form, 'Public link (optional)', 'url', item.url || '', {type: 'url', maxLength: 512, placeholder: 'https://…'});
      form.append(el('small', 'Use a public HTTPS link without sign-in details or tracking. Save a WEBTOON series list to check new chapters on demand.', 'muted'));
    } else {
      due = field(form, 'Date (optional)', 'due', item.due || '', {type: 'date'});
    }
    const notesLabel = el('label', 'Notes');
    const notes = Object.assign(el('textarea'), {rows: 4, maxLength: 1600, value: item.notes || '',
      autocomplete: 'off', placeholder: reading ? 'Your notes or a passage to summarize' : 'Steps, a manual location or details to remember'});
    notesLabel.append(notes);
    form.append(notesLabel, el('small', 'Saved on your Pi and included in backups. Keep passwords and private keys out.', 'muted'));
    submit(form, 'Save', () => update({action: 'save', item: {id: item.id, title: title.value.trim(),
      kind: type.value, place: place?.value.trim() || '', url: url?.value.trim() || '',
      due: due?.value || '', notes: notes.value.trim(), done: Boolean(item.done)}}, 'Saved on the Pi'));
    if (item.id) form.append(button('Remove', () => {
      if (confirm('Remove this item and its notes from your list?')) update({action: 'remove', id: item.id}, 'Removed');
    }, 'danger'));
    openDialog(item.id ? 'Edit item' : reading ? 'Add to Read' : 'Add to Home', form);
  }

  function external(label, url) {
    const a = el('a', label, 'ready');
    a.href = url;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    return a;
  }

  // Extractive summary. Score distinct, repeated terms and keep the best
  // two original sentences in source order. Never open the link or use
  // another note, later chapter or private service as context.
  function highlights(text) {
    const sentences = text.match(/[^.!?。！？\n]+[.!?。！？]*/gu) || [];
    const counts = new Map();
    const rows = sentences.map((value, index) => {
      const words = new Set(value.toLowerCase().match(/[\p{L}\p{N}]{3,}/gu));
      for (const word of words) counts.set(word, (counts.get(word) || 0) + 1);
      return {index, value: value.trim(), words};
    }).filter(r => r.value);
    for (const row of rows) {
      row.score = [...row.words].reduce((total, word) => total + counts.get(word) - 1, 0)
        / Math.sqrt(row.words.size || 1);
    }
    return rows.sort((a, b) => b.score - a.score).slice(0, 2).sort((a, b) => a.index - b.index)
      .map(r => r.value).join(' ') || text;
  }

  // The optional built-in model only sees a note selected by its owner.
  // Skip 'downloadable' and 'downloading' rather than provisioning a model.
  async function summarize(text, result) {
    const controller = new AbortController();
    const abort = () => {
      controller.abort();
      result.textContent = 'Browser AI unavailable. Use the excerpt below.';
    };
    const timer = setTimeout(abort, 12000);
    dialog.addEventListener('close', abort, {once: true});
    let session;
    result.textContent = 'Checking this browser’s summarizer…';
    try {
      const options = {format: 'plain-text', length: 'short', type: 'tldr'};
      if (await Summarizer.availability(options) !== 'available' || controller.signal.aborted || !result.isConnected) return;
      session = await Summarizer.create({...options, signal: controller.signal});
      const summary = await session.summarize(text, {signal: controller.signal});
      if (!controller.signal.aborted && summary.trim()) {
        result.replaceChildren(el('strong', 'Browser AI · check against your notes'), el('p', summary));
        return;
      }
    } catch {
      // The source and its offline extract remain available.
    } finally {
      clearTimeout(timer);
      dialog.removeEventListener('close', abort);
      session?.destroy();
      if (!result.querySelector('strong')) result.textContent = 'Browser AI unavailable. Use the excerpt below.';
    }
  }

  function download(name, content, type) {
    const a = el('a');
    const url = URL.createObjectURL(new Blob([content], {type}));
    a.href = url;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  // A single all-day entry. No alarm, guests, notes, link or live calendar access.
  function calendar(item) {
    const title = item.title.replace(/[\\,;]/g, ch => '\\' + ch);
    const stamp = new Date().toISOString().slice(0, 19).replace(/[-:]/g, '') + 'Z';
    const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Home Pi//Home//EN', 'BEGIN:VEVENT',
      'UID:' + item.id + '@homepi.invalid', 'DTSTAMP:' + stamp, 'DTSTART;VALUE=DATE:' + item.due.replaceAll('-', ''),
      'SUMMARY:' + title, 'END:VEVENT', 'END:VCALENDAR', ''];
    const encoder = new TextEncoder();
    const folded = lines.map(line => {
      let result = '', length = 0;
      for (const char of line) {
        const size = encoder.encode(char).length;
        if (length + size > 75) {
          result += '\r\n ';
          length = 1;
        }
        result += char;
        length += size;
      }
      return result;
    });
    download('home.ics', folded.join('\r\n'), 'text/calendar;charset=utf-8');
  }

  function detail(item) {
    const parts = [el('p', description(item), 'label')];
    if (item.url) {
      const link = new URL(item.url);
      if (link.protocol === 'https:' && !link.username && !link.password)
        parts.push(external('Open ' + link.hostname + ' ↗', link.href));
      if (comic(item) && ['webtoons.com', 'm.webtoons.com', 'www.webtoons.com'].includes(link.hostname)
          && link.pathname.endsWith('/list')) {
        const result = el('div', null, 'episodes');
        const check = button('Check chapters', async () => {
          check.disabled = true;
          result.textContent = 'Checking the publisher…';
          try {
            const data = await readerUI.post({action: 'chapters', id: item.id, revision: list.revision}, list.nonce);
            result.replaceChildren(el('small', 'Recent episodes · ' + date(data.checked), 'muted'));
            for (const episode of data.episodes) {
              result.append(external(episode.title + ' ↗', episode.url));
            }
          } catch (error) {
            result.textContent = error.message;
          } finally {
            check.disabled = false;
          }
        }, 'secondary');
        parts.push(check, el('p', 'Checks public titles via the Pi’s media VPN. Opens episodes on WEBTOON.', 'muted'), result);
      }
    }
    if (item.notes) {
      const full = el('p', item.notes, 'notes');
      if (area === 'read') {
        const result = el('div', null, 'excerpt');
        result.setAttribute('role', 'status');
        const extract = button('Summarize notes', () => {
          result.append(el('strong', 'Extracted on this device'), el('p', highlights(item.notes)));
          if (globalThis.Summarizer) {
            const output = el('div');
            const ai = button('Try browser AI on this note', () => {
              ai.remove();
              summarize(item.notes, output);
            }, 'secondary');
            result.prepend(ai, output);
          }
          extract.remove();
        }, 'secondary');
        parts.push(extract, result);
      }
      parts.push(full);
    }
    if (item.due) parts.push(button('Save calendar file', () => calendar(item), 'secondary'),
      el('p', 'Only the title and date are in the event. Import it into your personal calendar to set an alert.', 'muted'));
    const actions = el('div', null, 'actions');
    actions.append(button(area === 'read' ? 'Edit place & notes' : 'Edit', () => edit(item), 'primary'),
      toggle(item));
    parts.push(actions);
    openDialog(item.title, ...parts);
  }

  function toggle(item) {
    const label = item.done ? 'Reopen' : area === 'read' ? 'Finish' : 'Done';
    return button(label, () => update({action: 'save', item: {...item, done: !item.done}},
      item.done ? 'Reopened' : area === 'read' ? 'Moved to Finished' : 'Moved to Done', true), 'secondary');
  }

  function description(item) {
    return [kinds[area][item.kind], item.place, item.due].filter(Boolean).join(' · ');
  }

  function display() {
    if (!list) return;
    const normalize = value => value.normalize('NFKC').toLowerCase();
    const query = normalize($('#findPersonal').value).trim().split(/\s+/);
    const matches = value => {
      const text = normalize(value);
      return query.every(word => text.includes(word));
    };
    const books = readerUI.filter(matches);
    const root = $('#items');
    root.replaceChildren();
    $('#personalTools').hidden = view === 'open' && !list.items.length && !books.total;
    const views = $('#views');
    views.replaceChildren();
    for (const [key, name] of Object.entries(tabs[area])) {
      const a = link(name, area + '/' + key);
      if (key === view) a.setAttribute('aria-current', 'page');
      views.append(a);
    }
    const group = list.items.filter(fits);
    const items = group.filter(item => matches([item.title, description(item), item.notes].join(' ')));
    const total = group.length + books.total;
    const visible = items.length + books.visible;
    $('#personalCount').textContent = total ? visible + ' of ' + total + ' in ' + tabs[area][view] : '';
    if (!visible) {
      const box = el('div', null, 'empty');
      if (total || list.items.length || view !== 'open') {
        box.append(el('h2', total ? 'No results' : 'Nothing here yet'),
          el('p', total ? 'Try another title or a word from your notes.' : 'Choose a different view or add an item.', 'muted'));
      } else {
        const reading = area === 'read';
        box.append(el('h2', reading ? 'Keep your place' : 'What needs doing?'),
          el('p', reading ? 'Save a chapter, paper or talk. Your reading place stays separate from what you watch.'
            : 'Keep a short list, remember a warranty or save your evening routine. No notifications.', 'muted'));
        const choices = el('div', null, 'actions');
        for (const [key, name] of Object.entries(kinds[area]))
          choices.append(button('+ ' + name, () => edit({kind: key}), 'secondary'));
        box.append(choices);
      }
      root.append(box);
      return;
    }
    if (area === 'home' && view !== 'done') {
      items.sort((a, b) => (a.due || 'z').localeCompare(b.due || 'z'));
    }
    for (const item of items) {
      const row = el('article', null, 'entry');
      const body = el('div', null, 'body');
      const title = button(item.title, () => detail(item), 'title');
      body.append(title, el('p', description(item), 'muted'));
      row.append(body);
      if (area === 'home') row.append(toggle(item));
      else row.append(button('Edit place', () => edit(item), 'secondary'));
      root.append(row);
    }
  }

  // Only known publisher feed addresses. Never export private notes, custom
  // bookmark titles, reading progress or arbitrary links for a server to fetch.
  function feeds() {
    const choices = new Map();
    for (const item of list.items) {
      if (item.done || !comic(item) || !item.url) continue;
      const url = new URL(item.url);
      if (!['www.webtoons.com', 'webtoons.com', 'm.webtoons.com'].includes(url.hostname) ||
          !/^\/[a-z]{2}\/[a-z0-9-]+\/[a-z0-9-]+\/list$/i.test(url.pathname) ||
          !/^\?title_no=\d{1,10}$/.test(url.search)) continue;
      const id = url.searchParams.get('title_no');
      choices.set('WEBTOON ' + id, {label: item.title, category: 'Chapters',
        url: 'https://www.webtoons.com' + url.pathname.replace(/\/list$/, '/rss') + url.search});
    }
    for (const [id, label] of [['cs.SE', 'Software engineering'], ['cs.AI', 'Artificial intelligence'],
      ['cs.HC', 'Human-computer interaction']]) {
      choices.set('arXiv ' + id, {label, category: 'Research', url: 'https://rss.arxiv.org/rss/' + id});
    }
    const form = el('form');
    const checks = [];
    for (const [name, feed] of choices) {
      const line = el('label', null, 'feed-choice');
      const box = Object.assign(el('input'), {type: 'checkbox'});
      line.append(box, feed.label + ' · ' + name);
      checks.push({box, feed, name});
      form.append(line);
    }
    submit(form, 'Save OPML file', () => {
      const doc = document.implementation.createDocument(null, 'opml');
      doc.documentElement.setAttribute('version', '2.0');
      const body = doc.createElement('body');
      doc.documentElement.append(doc.createElement('head'), body);
      const groups = new Map();
      for (const {box, name, feed} of checks) {
        if (!box.checked) continue;
        if (!groups.has(feed.category)) {
          const group = doc.createElement('outline');
          group.setAttribute('text', feed.category);
          groups.set(feed.category, group);
          body.append(group);
        }
        const row = doc.createElement('outline');
        row.setAttribute('type', 'rss');
        row.setAttribute('text', name);
        row.setAttribute('xmlUrl', feed.url);
        groups.get(feed.category).append(row);
      }
      if (!groups.size) {
        $('#formError').textContent = 'Choose at least one feed.';
        return;
      }
      download('feeds.opml', new XMLSerializer().serializeToString(doc), 'text/xml;charset=utf-8');
      $('#formError').textContent = '';
    });
    openDialog('Choose feeds', el('p', 'Save a WEBTOON series list link to include its feed here. Some series have no working feed.'),
      el('p', 'Import this file in FreshRSS to start periodic checks. It contains the selected public feed addresses. Publishers see those requests.', 'muted'), form);
  }

  function shortcuts() {
    const parts = [];
    if (area === 'read') {
      parts.push(el('p', 'Open a publisher to find a public series link. Save the link and your place with + Add.', 'muted'),
        external('Browse free manga on itch.io ↗', 'https://itch.io/comics/newest/free/tag-manga'),
        external('Browse free manhwa on itch.io ↗', 'https://itch.io/comics/newest/free/tag-manhwa'),
        el('small', 'Look for a CBZ download. Save the file to your phone, then choose Import comic in Read.', 'muted'),
        external('MANGA Plus ↗', 'https://mangaplus.shueisha.co.jp/'),
        external('WEBTOON ↗', 'https://www.webtoons.com/en/'),
        external('arXiv ↗', 'https://arxiv.org/'));
      if (list) parts.push(button('Choose feeds for FreshRSS', feeds, 'secondary'));
    } else if (list) {
      parts.push(el('p', 'Edit a starter note before saving. These steps run only when you do them.', 'muted'),
        button('Wind down', () => edit({kind: 'routine', title: 'Wind down',
          notes: 'Save my place.\nDim the lights.\nSwitch on quiet mode and charge the phone.'}), 'secondary'),
        button('Warranty reminder', () => edit({kind: 'record', title: 'Check projector warranty',
          notes: 'Receipt location\nManual location\nWarranty end date'}), 'secondary'));
    }
    if (location.protocol === 'https:' && location.port === '8455' && location.hostname.endsWith('.ts.net')) {
      const site = 'https://' + location.hostname;
      const optional = el('details');
      optional.append(el('summary', 'Already set up on this Pi?'),
        el('p', 'Only open a service after verifying its address in your private bookmarks.', 'muted'));
      if (area === 'read') optional.append(external('FreshRSS · 8450 ↗', site + ':8450/'));
      else optional.append(external('Home Assistant · 8451 ↗', site + ':8451/'),
        external('Offline help sheet · 443 ↗', site + '/assets/home-help.pdf#page=7'));
      parts.push(optional);
    } else {
      parts.push(el('p', 'Use your verified private Library address for links to other Pi services.'));
    }
    openDialog('Shortcuts', ...parts);
  }

  return {visit, leave, display};
})();
