'use strict';

// The chart and watchlist are separate. Saved titles still work offline.
function episodeCode(row) {
  return 'S' + String(row.season).padStart(2, '0') + 'E' + String(row.episode).padStart(2, '0');
}
function entryName(row) {
  if (!row.kind) return row.title + ' · Ep. ' + row.episode;
  return row.title + ' (' + row.year + ')' + (row.kind === 'series' ? ' · ' + episodeCode(row) : '');
}
function chartsSwitch(enabled) {
  return button(enabled ? 'Enable movie and TV charts' : 'Turn off movie and TV charts', () =>
    load({action: 'charts', enabled}, enabled ? 'Checking both charts…' : 'Charts off. Saved titles kept.'),
  enabled ? 'primary' : 'secondary');
}
function manualTitle() {
  const form = el('form');
  const title = field(form, 'Title', 'title', $('#search').value.trim(), {required: true, maxLength: 160});
  const year = field(form, kind === 'movie' ? 'Release year' : 'Series premiere year', 'year', '',
    {required: true, type: 'number', min: 1870, max: 2100, inputMode: 'numeric'});
  submit(form, 'Save to watchlist', async () => {
    if (await load({action: 'save_title', kind, title: title.value, year: Number(year.value)})) location.hash = 'following';
  });
  openDialog(kind === 'movie' ? 'Save a movie' : 'Save a TV show',
    el('p', 'Use the title as it appears in your release. This entry stays on your Pi.'), form);
}
function importReleases(id) {
  const item = state.shelf[id];
  const form = el('form');
  const label = el('label', 'Magnet links · one per line');
  const links = Object.assign(el('textarea'), {required: true, rows: 4, spellcheck: false,
    placeholder: 'magnet:?xt=urn:btih:…', autocomplete: 'off', autocapitalize: 'off'});
  label.append(links);
  form.append(label);
  const name = field(form, 'Filename only if a single link has no name', 'name', '', {maxLength: 240, spellcheck: false});
  form.append(el('p', 'Use a movie title and year, or a TV title and episode such as S02E03. Include the series premiere year for remakes. Each link must match a single release or the whole batch stays here.', 'muted'));
  submit(form, 'Review matches', async () => {
    const payload = {action: 'import', magnets: links.value.trim(), name: name.value.trim(), id};
    if (payload.magnets.length > 6144 || new TextEncoder().encode(JSON.stringify(payload)).length > 8192) {
      $('#formError').textContent = 'This batch is too large. Try fewer links.';
      return;
    }
    if (await load(payload)) {
      if (id) showMatches(id);
      else location.hash = 'matches';
      window.scrollTo(0, 0);
    }
  });
  openDialog(item ? item.title + ' (' + item.year + ')' : 'Match your releases',
    el('p', 'Paste up to 25 links for titles on your watchlist. The Pi keeps the name and hash. Only Send to queue starts a torrent.'), form);
}
function saveTitle(item) {
  return button('+ Save', () => load({action: 'save_title', kind: item.kind, catalog: item.id, key: item.key},
    state.auto_releases ? 'Saved. Check Matches for recent releases.' : 'Saved. Turn on automatic releases in Watchlist.'), 'primary follow');
}
function detailsFor(item) {
  const parts = [el('p', item.kind === 'series' ? 'TV show · ' + item.year : 'Movie · ' + item.year, 'label')];
  if (item.id) {
    const description = el('p', 'Loading summary…');
    parts.push(description);
    summary(item.id, description);
  }
  if (item.episodes?.length) {
    parts.push(el('h3', 'Episodes in the chart'));
    for (const row of item.episodes) parts.push(el('p', [episodeCode(row), row.title, date(row.air_at)].filter(Boolean).join(' · ')));
    parts.push(el('p', 'The chart covers selected episodes. Dates may change.', 'muted'));
  }
  if (state.shelf[item.key]) {
    parts.push(button('Add magnet', () => importReleases(item.key), 'primary'),
      button('Remove from watchlist', () => {
        if (confirm('Remove this title and its unsent matches? History and the queue will stay as they are.')) {
          load({action: 'remove_title', id: item.key}, 'Removed from watchlist');
        }
      }, 'danger'));
  } else parts.push(saveTitle(item));
  openDialog(item.title, ...parts);
}
function screenCard(item, rank) {
  const card = el('article', null, 'entry');
  const stamp = el('div', rank ? 'Rank' : item.kind === 'series' ? 'TV' : 'Film', 'stamp');
  stamp.append(el('strong', rank || item.year));
  stamp.setAttribute('aria-hidden', 'true');
  const body = el('div', null, 'body');
  body.append(button(item.title, () => detailsFor(item), 'title'));
  const tags = rank ? [item.year, ...item.genres] : item.genres;
  if (tags?.length) body.append(el('div', tags.join(' · '), 'muted'));
  const hint = item.episodes?.at(-1);
  if (hint) body.append(el('div', episodeCode(hint) + ' · ' + date(hint.air_at, {month: 'short', day: 'numeric', year: 'numeric'}), 'time'));
  const last = state.history.find(entry => entry.id === item.key);
  if (last) {
    const place = last.watched ? 'Watched' : last.minutes ? 'At ' + last.minutes + ' min' : 'Sent';
    body.append(el('div', place + (last.season ? ' · ' + episodeCode(last) : ''), 'time ready'));
  }
  if ([...state.imports, ...state.suggestions].some(m => m.id === item.key)) body.append(reviewButton(item.key, item.title + ' (' + item.year + ')'));
  const action = !state.shelf[item.key] ? saveTitle(item)
    : rank ? button('Saved ✓', () => detailsFor(item), 'followed follow')
      : state.auto_releases ? button('Details', () => detailsFor(item), 'secondary follow')
        : button('Add magnet', () => importReleases(item.key), 'secondary follow');
  action.setAttribute('aria-label', action.textContent + ' · ' + item.title);
  card.append(stamp, body, action);
  content.append(card);
}
function chart() {
  const source = state.sources[kind];
  if (!source.active) return empty('Browse popular titles',
    'Opt in to both Cinemeta charts. The Pi checks them every six hours through the media VPN. Searches stay local. You can also save titles by hand.', chartsSwitch(true));
  const rows = state.charts[kind];
  if (!rows.length) return empty(source.failed ? 'Chart unavailable' : 'Waiting for the chart',
    'Check Sources for updates. You can still add a title by hand.');
  const query = $('#search').value.trim().normalize('NFKC').toLowerCase();
  const results = rows.map((row, i) => ({row, rank: i + 1})).filter(({row}) =>
    [row.title, String(row.year), ...row.genres].some(x => x.normalize('NFKC').toLowerCase().includes(query)));
  $('#summary').textContent = results.length + ' of ' + rows.length + ' · Cinemeta · ' + (source.failed ? 'Last available ' : 'Updated ') + date(source.checked);
  if (!results.length) return empty('Outside this chart', 'Check your spelling or add the title and year yourself.');
  for (const item of results) screenCard(item.row, item.rank);
}
function savedTitles() {
  for (const format of ['movie', 'series']) {
    const saved = Object.entries(state.shelf).filter(([, item]) => item.kind === format);
    if (saved.length) content.append(el('h2', format === 'series' ? 'TV shows' : 'Movies'));
    for (const [key, item] of saved.reverse()) {
      screenCard(state.charts[format].find(row => row.key === key) || {...item, key});
    }
  }
}
function releaseCard(row) {
  const item = state.shelf[row.id];
  const card = el('article', null, 'sheet');
  card.append(el('div', item.kind === 'series' ? 'TV show' : 'Movie', row.ambiguous || row.reason ? 'label held' : 'badge ready'),
    el('h2', entryName({...item, ...row, title: item.title})), el('p', row.title), hashLabel(row.hash),
    el('p', (row.quality ? row.quality + ' · ' : '') + 'Check audio, subtitles and file contents in Kodi.', 'muted'));
  const actions = el('div', null, 'actions');
  if (row.reason) card.append(el('p', row.reason, 'held'));
  else if (row.ambiguous) card.append(el('p', 'This name now matches several titles. Discard it and use a release with the year.', 'held'));
  else if (!state.pending && !state.queue_pause) {
    actions.append(sendButton('queue_screen', row));
  }
  actions.append(button('Discard match', () => load({action: 'discard', hash: row.hash}, 'Match discarded'), 'secondary'));
  card.append(actions);
  content.append(card);
}

function releaseChecks() {
  const group = el('div', null, 'checks');
  for (const key of ['films', 'episodes']) {
    const source = state.sources[key];
    if (!source.active) continue;
    const label = key === 'films' ? 'Movies · YTS' : 'TV · showRSS';
    const last = source.checked ? 'Checked ' + date(source.checked, {hour: 'numeric', minute: '2-digit'}) : 'First check pending';
    const line = el('div', null, 'row');
    const status = !state.connected ? 'Waiting for VPN' : source.busy ? 'Checking…'
      : source.failed ? 'Unavailable · retry scheduled' : last;
    line.append(el('strong', label), el('span', status, source.failed ? 'held' : 'time'));
    group.append(line);
  }
  return group;
}

function releaseSettings() {
  const on = state.auto_releases;
  const box = el('div', null, 'release-settings');
  const row = el('div', null, 'row');
  const toggle = button(on ? 'On' : 'Off', () => load({action: 'auto_releases', enabled: !on},
    on ? 'Checks off. Imports and history kept.' : 'Automatic checks on. Only you can send releases.'), on ? 'primary' : 'secondary');
  toggle.setAttribute('role', 'switch');
  toggle.setAttribute('aria-checked', String(on));
  toggle.setAttribute('aria-label', 'Automatic releases');
  row.append(el('h3', 'Automatic releases'), toggle);
  box.append(row, el('p', 'Save a movie to check YTS every 10 minutes or a show to check showRSS every 30 minutes. The Pi matches your watchlist locally.', 'muted'));
  if (on) box.append(releaseChecks());
  else box.append(el('p', 'Review each match before anything starts.', 'muted'));
  return box;
}

function suggestedReleases(suggestions) {
  const slots = new Map();
  for (const row of suggestions) {
    const key = [row.id, row.season, row.episode].join('/');
    if (!slots.has(key)) slots.set(key, []);
    slots.get(key).push(row);
  }
  for (const rows of slots.values()) {
    const first = rows[0];
    const item = state.shelf[first.id];
    const card = el('article', null, 'sheet');
    card.append(el('div', (item.kind === 'movie' ? 'Movie' : 'TV show') + ' · ' + feeds[first.source],
      first.reason ? 'label held' : 'badge ready'),
      el('h2', entryName({...item, season: first.season, episode: first.episode})));
    card.append(suggestionOption(first));
    alternatives(card, rows, suggestionOption);
    content.append(card);
  }
}

function suggestionOption(row) {
  const option = el('div', null, 'option');
  const evidence = [row.quality || 'Resolution unknown'];
  if (row.size) evidence.push((row.size / 1073741824).toFixed(2) + ' GiB');
  if (row.seeders != null) evidence.push(row.seeders + ' seeders');
  else if (!row.reason) evidence.push('Seeders unknown');
  const seen = el('span', age(row.last_seen));
  seen.dataset.seen = row.last_seen;
  const timing = el('p', null, 'muted');
  timing.append(seen, ' · Posted ' + date(row.published));
  option.append(el('strong', evidence.join(' · ')), el('p', row.title), timing, hashLabel(row.hash));
  if (row.source === 'episodes' && !row.year)
    option.append(el('p', 'The release omits the premiere year. Check for remakes.', 'muted'));
  if (row.reason) option.append(el('p', row.reason, 'held'));
  else option.append(sendButton('queue_auto', row));
  return option;
}
