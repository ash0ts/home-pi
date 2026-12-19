'use strict';

const $ = selector => document.querySelector(selector);
const dialog = $('dialog');
const feeds = {catalog: 'AniList', subs: 'AnimeSchedule.net', releases: 'Anime Tosho', movie: 'Cinemeta · Movies', series: 'Cinemeta · TV shows',
  films: 'YTS', episodes: 'showRSS'};
const pages = {
  watch: ['Tonight', 'Pick up where you left off or review the next release.'],
  discover: ['Discover', 'Follow a series to check for releases. Only you can send a match to the queue.'],
  following: ['Watchlist', 'Save a title once, then review releases in Matches. Tap a title for details and settings.'],
  matches: ['Matches', 'Check the filename and language claims. Only send releases you have permission to share.'],
  history: ['Watch history', 'In Kodi, refresh Favourites → Home Pi. Open movie for films or tv for shows and anime. Kodi keeps its own resume point.']
};
let state, page, kind, filter, writing = false, requestID = 0, timer, refreshTimer;
let reviewId, lastSent, unconfirmedHash;
let area, deferredRoute = false;
const queueActions = new Set(['queue', 'queue_screen', 'queue_auto', 'check', 'dismiss']);
const content = $('#content');

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function button(label, fn, cls) {
  const b = el('button', label, cls);
  b.type = 'button';
  b.onclick = fn;
  return b;
}
function link(label, target) {
  const a = el('a', label, 'ready');
  a.href = '#' + target;
  return a;
}
function note(message) {
  $('#toast').textContent = message;
  clearTimeout(timer);
  if (message) timer = setTimeout(() => $('#toast').textContent = '', 4000);
}
function date(seconds, opts = {month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'}) {
  return new Date(seconds * 1000).toLocaleString(undefined, opts);
}
function empty(title, help, action) {
  const node = el('div', null, 'empty');
  node.append(el('h3', title), el('p', help, 'muted'));
  if (action) node.append(action);
  content.append(node);
}
function openDialog(title, ...nodes) {
  $('#dialogTitle').textContent = title;
  $('#formError').textContent = '';
  $('#detail').replaceChildren(...nodes);
  dialog.showModal();
  dialog.scrollTop = 0;
}
function field(form, label, key, value, options = {}) {
  const wrap = el('label', label);
  const input = Object.assign(el('input'), {name: key, value, autocomplete: 'off'}, options);
  wrap.append(input);
  form.append(wrap);
  return input;
}
function submit(form, label, fn) {
  form.append(el('button', label, 'primary'));
  form.onsubmit = event => {
    event.preventDefault();
    fn();
  };
}

async function readJSON(url, options = {}) {
  const controller = new AbortController();
  // Allow the gateway to finish its bounded queue call. Never replay a write.
  const timer = setTimeout(() => controller.abort(), options.method === 'POST' ? 32000 : 12000);
  try {
    const response = await fetch(url, {...options, cache: 'no-store', signal: controller.signal});
    return {ok: response.ok, data: await response.json()};
  } finally {
    clearTimeout(timer);
  }
}

function showError(message) {
  if (dialog.open) {
    $('#formError').textContent = message;
    $('#formError').scrollIntoView({block: 'nearest'});
  } else {
    $('#notice').replaceChildren(message, button('Refresh', () => load()));
    $('#notice').scrollIntoView({block: 'nearest'});
  }
}

// Don't let navigation hand a reply to another section's open form.
function finishWrite() {
  writing = false;
  if (deferredRoute) {
    deferredRoute = false;
    route();
  }
}

function displayState(data, queueHash) {
  state = data;
  const delayed = unconfirmedHash;
  unconfirmedHash = null;
  queueHash = queueHash || delayed;
  $('#notice').replaceChildren();
  if (queueHash) lastSent = data.history.find(row => row.hash === queueHash);
  render();
  if (delayed && !lastSent && !data.pending) {
    showError('No confirmation in History. Check Media queue before sending again.');
  }
  if (queueHash && lastSent && page === 'matches') $('#receipt')?.scrollIntoView({block: 'nearest'});
}

async function recoverQueue(payload, message) {
  // A timeout can mean the add succeeded. Only a read can establish the next action.
  lastSent = null;
  try {
    const {ok, data} = await readJSON('./api');
    if (!ok) throw new Error();
    displayState(data, payload.hash);
    if (data.pending) {
      if (page !== 'history') $('#status').scrollIntoView({block: 'nearest'});
      else showError(message || 'Queue check interrupted. Check again when connected.');
    } else if (lastSent) {
      note('Confirmed in History. No need to send again.');
    } else {
      showError(message || 'Send unconfirmed. Check Media queue before sending again.');
    }
  } catch {
    unconfirmedHash = payload.hash;
    render();
    showError('Queue status unknown. Reconnect to Tailscale and refresh before sending again.');
  }
}

async function load(payload, success, refresh = false) {
  const queue = queueActions.has(payload?.action);
  if (writing || (queue && unconfirmedHash)) return;
  const id = ++requestID;
  if (payload) {
    note('');
    writing = true;
    document.querySelectorAll('button:not(#close)').forEach(b => b.disabled = true);
  }
  try {
    if (refresh && state) {
      const {ok, data: current} = await readJSON('./status');
      if (!ok) throw new Error();
      if (id !== requestID) return;
      if (!unconfirmedHash && current.revision === state.revision && !$('#notice').hasChildNodes()) {
        state.now = current.now;
        for (const node of content.querySelectorAll('[data-seen]')) node.textContent = age(Number(node.dataset.seen));
        return;
      }
    }
    const {ok, data} = await readJSON('./api', payload ? {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-Home-Pi': state.nonce},
      body: JSON.stringify(payload)
    } : undefined);
    if (id !== requestID) return;
    if (!ok) {
      const error = data.error || 'Reopen the library and check your owner login.';
      if (queue) await recoverQueue(payload, error);
      else showError(error);
      return;
    }
    if (payload && dialog.open) dialog.close();
    displayState(data, queue ? payload.hash : null);
    if (success) note(success);
    if (payload && (['charts', 'auto_releases'].includes(payload.action) && payload.enabled ||
      payload.action === 'save_title' && state.auto_releases)) scheduleRefresh(2000);
    return true;
  } catch {
    if (id !== requestID) return;
    $('#status').textContent = '';
    if (queue) await recoverQueue(payload);
    else showError('Could not reach the library. Check Tailscale and your owner login.' +
      (payload ? ' Refresh to see whether your changes were saved.' : ''));
  } finally {
    if (payload) {
      document.querySelectorAll('button').forEach(b => b.disabled = false);
      finishWrite();
    }
  }
}

function sources() {
  if (!state) return load();
  const items = [el('p', state.connected ? 'Media VPN health check passed.' : 'Media VPN unavailable. Sending is paused.')];
  items.push(releaseSettings());
  for (const [key, source] of Object.entries(state.sources)) {
    if (key === 'films' || key === 'episodes') continue;
    const last = source.checked ? 'Last updated ' + date(source.checked) : 'No update yet';
    const status = !source.active ? (key === 'releases' ? 'Starts when you follow an anime' : 'Optional')
      : source.busy ? 'Updating…' : source.failed ? 'Update failed · ' + last : last;
    items.push(el('h3', feeds[key]), el('p', status, source.failed ? 'held' : 'muted'));
  }
  items.push(el('p', 'The Pi checks anime broadcasts hourly, sub estimates every 30 minutes and anime releases every 10 minutes.', 'muted'));
  items.push(el('p', 'Optional Cinemeta charts refresh every six hours. Turning them off keeps your watchlist and release settings.', 'muted'),
    chartsSwitch(!state.sources.movie.active));
  if (state.sources.subs.active) {
    items.push(el('p', 'Disconnecting removes saved sub holds. The Pi will use broadcast times only.', 'muted'));
    items.push(button('Disconnect and remove token', () => load({action: 'disconnect'}, 'Sub estimates disconnected'), 'secondary'));
  } else {
    const form = el('form');
    const input = field(form, 'Optional AnimeSchedule.net app token', 'token', '', {type: 'password', required: true, maxLength: 4096});
    form.append(el('p', 'Adds estimated English sub times. Saved privately on this Pi and included in backups.', 'muted'));
    submit(form, 'Connect AnimeSchedule', () => load({action: 'connect', token: input.value}, 'Token saved. Checking the schedule…'));
    items.push(form);
  }
  openDialog('Sources', ...items);
}

function follow(s) {
  return button('+ Follow', () => load({action: 'follow', id: s.id}, 'Following ' + s.title + '. See Matches for releases.'), 'primary follow');
}
async function summary(id, node) {
  try {
    const {ok, data} = await readJSON('./summary/' + encodeURIComponent(id));
    if (!ok) throw new Error();
    node.textContent = data.description || '';
  } catch {
    node.textContent = 'Summary unavailable.';
  }
}
function settings(s) {
  const pref = state.following[s.id];
  const items = [];
  if (s.episode) {
    const description = el('p', 'Loading summary…');
    items.push(description);
    summary(s.id, description);
  }
  if (s.aliases?.length) items.push(el('p', s.aliases.join(' · '), 'muted'));
  items.push(el('p', 'AniList #' + s.id, 'label'));
  if (!pref) return openDialog(s.title, ...items, follow(s));
  const form = el('form');
  const alias = field(form, 'Alternate release title', 'alias', pref.alias, {maxLength: 240});
  const offset = field(form, 'Episode offset', 'offset', pref.offset, {type: 'number', required: true, min: -9999, max: 9999});
  const hint = el('p', null, 'muted');
  function explain() {
    const ep = s.episode || 1;
    hint.textContent = 'Episode ' + ep + ' looks for release ' + (ep + Number(offset.value)) +
      (alias.value.trim() ? ' under this alternate title only.' : ' under all titles.') + ' Check the numbering before saving.';
  }
  alias.oninput = offset.oninput = explain;
  explain();
  form.append(hint);
  const group = field(form, 'Preferred release group', 'group', pref.group, {maxLength: 64, placeholder: 'Group name without brackets'});
  submit(form, 'Save matching rules', () => load({action: 'preferences', id: s.id, alias: alias.value,
    offset: Number(offset.value), group: group.value}, 'Matching updated'));
  items.push(form, button('Unfollow series', () => load({action: 'unfollow', id: s.id}, 'Unfollowed. History kept.'), 'danger'));
  openDialog(s.title, ...items);
}
function timing(s) {
  const info = el('div', null, 'meta');
  if (!s.episode) {
    info.append(el('span', 'Outside the current schedule', 'muted'));
    return info;
  }
  const air = (s.air_at > state.now ? 'Airs ' : 'Aired ') + date(s.air_at);
  info.append(el('strong', 'Ep. ' + s.episode), el('span', air, 'time'));
  if (s.unresolved) info.append(el('span', 'Conflicting sub estimates', 'held'));
  else if (s.delayed) info.append(el('span', 'Delayed', 'held'));
  if (s.sub_at) info.append(el('span', 'Subs est. ' + date(s.sub_at), 'time'));
  return info;
}
function seriesCard(s, next) {
  const row = el('article', null, 'entry');
  const stamp = el('div', null, 'stamp');
  stamp.setAttribute('aria-hidden', 'true');
  if (s.air_at) stamp.append(date(s.air_at, {weekday: 'short'}), el('strong', date(s.air_at, {day: '2-digit'})));
  else stamp.append('—');
  const body = el('div', null, 'body');
  body.append(button(s.title, () => settings(s), 'title'), timing(s));
  if (next) body.append(timing(next));
  if (state.matches.some(m => m.id === s.id)) body.append(reviewButton(s.id, s.title));
  const action = state.following[s.id] ? button('Following ✓', () => settings(s), 'followed follow') : follow(s);
  action.setAttribute('aria-label', action.textContent + ' · ' + s.title);
  row.append(stamp, body, action);
  content.append(row);
}
function catalog() {
  const groups = new Map();
  for (const s of state.shows) {
    if (!groups.has(s.id)) groups.set(s.id, {});
    const g = groups.get(s.id);
    if (s.air_at > state.now) {
      if (!g.next || s.air_at < g.next.air_at) g.next = s;
    } else if (!g.aired || s.air_at > g.aired.air_at) g.aired = s;
  }
  if (page === 'following') {
    const rows = Object.entries(state.following);
    if (Object.keys(state.shelf).length) content.append(releaseSettings());
    savedTitles();
    if (Object.keys(state.shelf).length) content.append(button('Add magnets', () => importReleases(), 'secondary'));
    if (!rows.length && !content.childElementCount) return empty('Your watchlist is empty', 'Save a movie or TV show, or follow an anime.', link('Discover →', 'discover'));
    if (rows.length) content.append(el('h2', 'Anime'));
    for (const [id, pref] of rows) {
      const {aired, next} = groups.get(id) || {};
      seriesCard(aired || next || {id, title: pref.title}, aired && next);
    }
    return;
  }
  const query = $('#search').value.trim().toLowerCase().normalize('NFKC');
  const rows = [...groups.values()].map(g => filter === 'popular' ? g.aired || g.next : g[filter])
    .filter(s => s && [s.title, ...s.aliases].some(name => name.toLowerCase().normalize('NFKC').includes(query)));
  rows.sort((a, b) => filter === 'popular' ? b.popularity - a.popularity : (a.air_at - b.air_at) * (filter === 'aired' ? -1 : 1));
  if (!groups.size) return empty('Waiting for AniList', 'The first schedule can take a moment. Check Sources if it stays empty.');
  $('#summary').textContent = rows.length + ' of ' + groups.size + ' series · ' + (filter === 'popular' ? 'Weekly schedule' : filter === 'aired' ? 'Past 7 days' : 'Next 7 days');
  if (!rows.length) return empty('No titles here', 'Try another title, alias or time range. Search covers this schedule only.');
  for (const s of rows) seriesCard(s);
}

function age(seen) {
  const minutes = Math.floor((state.now - seen) / 60);
  if (minutes < 0) return 'Check the Pi clock';
  if (!minutes) return 'Seen just now';
  return minutes < 60 ? 'Seen ' + minutes + ' min ago' : 'Last seen ' + date(seen);
}
function hashLabel(hash) {
  const label = el('p', 'Info hash ', 'muted');
  label.append(el('code', hash));
  return label;
}
function showMatches(id) {
  // Keep title names, hashes and provider identifiers out of the URL.
  history.pushState({review: id}, '', '#matches/title');
  route();
}
function reviewButton(id, title) {
  const review = button('Review matches →', () => showMatches(id), 'review');
  review.setAttribute('aria-label', 'Review matches for ' + title);
  return review;
}
function sendButton(action, row) {
  return button('Send to queue', () => load({action, id: row.id, season: row.season,
    episode: row.episode, hash: row.hash}), 'primary');
}
function kodiFolder(entry) {
  return entry.kind === 'movie' ? 'movie' : 'tv';
}
function alternatives(card, rows, build) {
  if (rows.length < 2) return;
  const more = el('details');
  more.append(el('summary', 'Other releases (' + (rows.length - 1) + ')'), ...rows.slice(1).map(build));
  card.append(more);
}
function option(m) {
  const node = el('div', null, 'option');
  const row = el('div', null, 'row');
  const text = el('div', null, 'body');
  text.append(el('strong', [m.group || 'Unlisted group', m.quality, m.revision > 1 ? 'v' + m.revision : ''].filter(Boolean).join(' · ')));
  text.append(el('p', 'Language claims · ' + m.subtitles, 'muted'));
  text.append(el('p', m.title));
  const stats = [m.seeders == null ? 'Seeders unknown' : m.seeders + ' seeders', 'Posted ' + date(m.published)];
  if (m.size) stats.push((m.size / 1073741824).toFixed(2) + ' GiB');
  const seen = el('span', age(m.last_seen));
  seen.dataset.seen = m.last_seen;
  const evidence = el('p', null, 'muted');
  evidence.append(seen, ' · ' + stats.join(' · '));
  text.append(evidence, hashLabel(m.hash));
  row.append(text);
  if (m.eligible) row.append(sendButton('queue', m));
  else text.append(el('p', m.reason, 'held'));
  node.append(row);
  return node;
}
function matches() {
  const forTitle = row => !reviewId || row.id === reviewId;
  const anime = state.matches.filter(forTitle);
  const imports = state.imports.filter(forTitle);
  const suggestions = state.suggestions.filter(forTitle);
  if (lastSent && forTitle(lastSent)) {
    const receipt = el('article', null, 'receipt');
    receipt.id = 'receipt';
    receipt.setAttribute('role', 'status');
    const instructions = el('p', 'Refresh Kodi → Favourites → Home Pi. Look in ');
    instructions.append(el('b', kodiFolder(lastSent)), ' when the file appears. Already queued files keep their original folder.');
    receipt.append(el('strong', 'Sent · ' + entryName(lastSent)), instructions, link('View history →', 'history'));
    content.append(receipt);
  }
  if ((reviewId || lastSent) && !anime.length && !imports.length && !suggestions.length) {
    if (!content.childElementCount) empty('No remaining matches for this title',
      'Check your watchlist for updates or review other titles.', link('View watchlist →', 'following'));
    return;
  }
  const saved = Object.keys(state.shelf).length;
  if (!reviewId && saved && state.auto_releases) content.append(releaseChecks());
  for (const row of imports) releaseCard(row);
  suggestedReleases(suggestions);
  if (!state.sources.releases.active || (reviewId && !anime.length)) {
    if (!imports.length && !suggestions.length) {
      if (saved && state.auto_releases) {
        const live = ['films', 'episodes'].some(k => state.sources[k].active && state.sources[k].checked && !state.sources[k].failed);
        empty(live ? 'No new matches' : 'Waiting for release checks', 'Recent lists can miss older titles. You can still import a magnet.', link('View watchlist →', 'following'));
      } else empty('No matches yet', 'Follow an anime, or save a movie or show and enable automatic releases on your watchlist.',
        saved ? link('View watchlist →', 'following') : link('Discover →', 'discover'));
    }
    return;
  }
  if (content.childElementCount) content.append(el('h2', 'Anime'));
  const feed = state.sources.releases;
  if (feed.checked && !state.pause) {
    const clock = {hour: 'numeric', minute: '2-digit'};
    $('#summary').textContent = 'Anime checked ' + date(feed.checked, clock) +
      (feed.next > state.now ? ' · Next check around ' + date(feed.next, clock) : ' · Updating soon');
  }
  const slots = new Map();
  for (const m of anime) {
    const key = m.id + '-' + m.episode;
    if (!slots.has(key)) slots.set(key, []);
    slots.get(key).push(m);
  }
  if (!slots.size) return empty(state.pause ? 'Waiting for updates' : 'No unsent matches',
    'Check the broadcast time and alternate title under Watchlist. The latest feed may miss older episodes.', link('View watchlist →', 'following'));
  content.append(el('p', 'Filenames cannot verify dialogue or timing. Sample Japanese audio and full English subtitles in Kodi.', 'muted'));
  for (const rows of [...slots.values()].sort((a, b) => Number(b[0].eligible) - Number(a[0].eligible) || b[0].published - a[0].published)) {
    const first = rows[0];
    const s = state.shows.find(s => s.id === first.id && s.episode === first.episode);
    const card = el('article', null, 'sheet');
    card.append(el('div', first.eligible ? 'Review match' : 'On hold', first.eligible ? 'badge ready' : 'label held'),
      el('h2', s.title), timing(s), option(first));
    alternatives(card, rows, option);
    content.append(card);
  }
}
function progress(entry) {
  const form = el('form');
  const minutes = field(form, 'Minutes watched', 'minutes', entry.minutes, {type: 'number', required: true, min: 0, max: 999});
  submit(form, 'Save place', () => load({action: 'progress', hash: entry.hash, minutes: Number(minutes.value), watched: entry.watched}, 'Place saved on the Pi'));
  const forget = button('Remove this entry', () => {
    if (confirm('Allow another release to be sent? This clears the phone entry only. The torrent stays in Media queue.')) {
      load({action: 'forget', hash: entry.hash}, 'Entry cleared');
    }
  }, 'danger');
  openDialog(entryName(entry), el('p', entry.release, 'muted'), form, forget);
}
function queueCheck(entry) {
  const check = button('Check queue entry', async () => {
    if (writing) return;
    check.disabled = true;
    const result = el('p', 'Reading the queue…', 'muted');
    result.setAttribute('role', 'status');
    openDialog(entryName(entry), result);
    try {
      const {ok, data} = await readJSON('./queue-check', {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-Home-Pi': state.nonce},
        body: JSON.stringify({hash: entry.hash})
      });
      if (data.error) {
        result.textContent = data.error;
        return;
      }
      if (!ok || typeof data.listed !== 'boolean') throw new Error();
      result.textContent = data.listed
        ? 'In the queue. Refresh Kodi → Favourites → Home Pi and check the ' + kodiFolder(entry) +
          ' folder. A file may still be waiting for peers or metadata.'
        : 'Missing from the queue at this check. Let it finish loading and check your Media queue bookmark before trying again.';
    } catch {
      result.textContent = 'Queue status unknown. Check the media VPN and try again. Nothing was resent.';
    } finally {
      check.disabled = false;
    }
  }, 'secondary');
  return check;
}

function tonight() {
  // Keep one next action per title. An unfinished viewing takes precedence
  // over another episode. Pending sends always go through History.
  const rows = new Map();
  for (const entry of state.history) {
    if (entry.watched) continue;
    const rank = entry.minutes ? 0 : 1;
    if (rows.has(entry.id) && rows.get(entry.id).rank <= rank) continue;
    rows.set(entry.id, {entry, rank, title: entryName(entry)});
  }
  if (!unconfirmedHash && !state.pending) {
    for (const match of [...state.matches, ...state.imports, ...state.suggestions]) {
      const saved = state.shelf[match.id] || state.following[match.id];
      if (!saved) continue;
      const reason = match.reason || (match.ambiguous && 'Check title and year') || state.queue_pause;
      const rank = reason ? 3 : 2;
      const old = rows.get(match.id);
      if (old?.rank < rank) continue;
      if (old?.rank === rank) {
        const order = (match.season || 0) - (old.entry.season || 0) || match.episode - old.entry.episode;
        if (order >= 0) continue;
      }
      rows.set(match.id, {rank, entry: match, reason, title: entryName({...match, ...saved})});
    }
  }
  if (!rows.size) {
    if (state.pending || unconfirmedHash) return;
    const saved = Object.keys(state.following).length + Object.keys(state.shelf).length;
    return empty(saved ? 'Nothing to review yet' : 'What do you want to watch?',
      saved ? 'Check the schedule and release settings for your saved titles.' : 'Follow anime or save a movie or TV show. You choose each release.',
      saved ? link('My watchlist →', 'following') : link('Browse titles →', 'discover'));
  }
  let last;
  for (const {entry, title, rank, reason} of [...rows.values()].sort((a, b) => a.rank - b.rank)) {
    if (rank !== last) content.append(el('h2', ['Continue watching', 'Sent to queue', 'For review', 'On hold'][rank]));
    last = rank;
    const card = el('article', null, 'entry tonight');
    const body = el('div', null, 'body');
    body.append(el('h3', title));
    const actions = el('div', null, 'actions');
    if (rank < 2) {
      body.append(el('p', entry.minutes ? entry.minutes + ' min saved here · Kodi resumes separately' :
        'Check for the file in Kodi · ' + kodiFolder(entry), 'muted'));
      actions.append(button('Save place', () => progress(entry), 'secondary'));
      if (!state.pending) actions.append(queueCheck(entry));
    } else {
      const recent = el('span', entry.last_seen ? age(entry.last_seen) : 'Manually added');
      if (entry.last_seen) recent.dataset.seen = entry.last_seen;
      const line = el('p', reason ? reason + ' · ' : '', reason ? 'held' : 'muted');
      line.append(recent);
      body.append(line);
      actions.append(reviewButton(entry.id, title));
    }
    card.append(body, actions);
    content.append(card);
  }
}
function historyPage() {
  if (state.pending) {
    const entry = state.pending;
    const card = el('article', null, 'sheet');
    card.append(el('p', 'Pending · ' + date(entry.sent), 'label held'), el('h3', entryName(entry)),
      el('p', entry.release), hashLabel(entry.hash));
    if (entry.busy) card.append(el('p', 'Waiting for the media queue…'));
    else {
      const check = action => load({action, hash: entry.hash, decision: entry.decision});
      card.append(el('p', entry.missing ? 'This hash was absent at the last check. Wait for the queue to finish loading before clearing.'
        : 'Check whether the queue received this hash. This will never send it again.'));
      const actions = el('div', null, 'actions');
      actions.append(button('Check queue', () => check('check'), 'primary'));
      if (entry.missing) actions.append(button('Clear pending', () => {
        if (confirm('Check once more and clear this decision if the hash is still absent? You can then approve a new match.')) check('dismiss');
      }, 'danger'));
      card.append(actions);
    }
    content.append(card);
  }
  if (!state.history.length && !state.pending) return empty('Nothing sent yet', 'Titles appear here after you send a match.', link('Check matches →', 'matches'));
  const groups = {'In progress': [], 'Sent to queue': [], Watched: []};
  for (const entry of state.history) {
    const group = entry.watched ? 'Watched' : entry.minutes ? 'In progress' : 'Sent to queue';
    groups[group].push(entry);
  }
  for (const [title, entries] of Object.entries(groups)) {
    if (!entries.length) continue;
    content.append(el('h2', title));
    for (const entry of entries) {
      const watched = entry.watched;
      const card = el('article', null, 'sheet');
      card.append(el('p', 'Sent ' + date(entry.sent), 'label'), el('h3', entryName(entry)),
        el('p', entry.release, 'muted'), hashLabel(entry.hash));
      const actions = el('div', null, 'actions');
      actions.append(button(entry.minutes ? 'At ' + entry.minutes + ' min' : 'Save place', () => progress(entry), 'secondary'),
        ...(state.pending ? [] : [queueCheck(entry)]),
        button(watched ? 'Mark unwatched' : 'Mark watched', () => load({action: 'progress', hash: entry.hash,
          minutes: entry.minutes, watched: !watched}, 'History updated'), watched ? '' : 'primary'));
      card.append(actions);
      content.append(card);
    }
  }
}

function render() {
  if (!state) return;
  const ready = new Set(state.matches.filter(m => m.eligible).map(m => m.id + '-' + m.episode));
  if (!state.pending && !state.queue_pause) {
    for (const m of [...state.imports, ...state.suggestions]) if (!m.ambiguous && !m.reason) ready.add([m.id, m.season, m.episode].join('/'));
  }
  const count = unconfirmedHash ? 0 : ready.size;
  $('#count').textContent = count;
  $('#count').hidden = !count;
  $('#credit').hidden = !state.sources.subs.active;
  $('#chartCredit').hidden = !state.sources.movie.active;
  const failed = ['catalog', 'releases', 'subs'].filter(key => state.sources[key].failed).map(key => feeds[key]);
  const animePause = failed.length ? failed.join(', ') + ' unavailable. Anime sends paused. See Sources.' : state.pause;
  const status = $('#status');
  const showAnime = !kind && page !== 'history' && !state.shelf[reviewId] &&
    (page === 'discover' || state.sources.releases.active);
  status.textContent = state.queue_pause || (showAnime ? animePause : '');
  if (kind && state.sources[kind].failed) status.append(' Chart update failed. Your watchlist still works.');
  if (state.pending && page !== 'history' && !unconfirmedHash) $('#status').append(' New sends paused. ', link('Check pending send →', 'history'));
  $('#summary').textContent = '';
  $('#kinds').hidden = page !== 'discover';
  $('#tools').hidden = page !== 'discover' || Boolean(kind && !state.charts[kind].length);
  for (const a of document.querySelectorAll('#kinds a')) {
    if (a.hash === (kind ? '#discover/' + kind : '#discover')) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  $('#filters').hidden = Boolean(kind);
  const tools = $('#shelfTools');
  tools.replaceChildren();
  if (kind) tools.append(button(kind === 'movie' ? '+ Add movie' : '+ Add TV show', manualTitle, 'secondary'),
    link('My watchlist →', 'following'));
  if (reviewId) tools.append(link('← All matches', 'matches'));
  else if (page === 'matches' && Object.keys(state.shelf).length)
    tools.append(button('Add magnets', () => importReleases(), 'secondary'));
  tools.hidden = !tools.childElementCount;
  for (const b of document.querySelectorAll('[data-filter]')) b.setAttribute('aria-pressed', String(b.dataset.filter === filter));
  content.replaceChildren();
  if (unconfirmedHash && ['watch', 'matches', 'history'].includes(page))
    return empty('Waiting for queue status', 'Refresh to check the last decision. The app will not resend it.');
  if (page === 'watch') tonight();
  else if (page === 'history') historyPage();
  else if (page === 'matches') matches();
  else if (kind) chart();
  else catalog();
}
function route() {
  if (writing) {
    deferredRoute = true;
    return;
  }
  const [name, tab] = location.hash.slice(1).split('/');
  const previous = area;
  area = ['read', 'home'].includes(name) ? name : 'watch';
  if (dialog.open) dialog.close();
  note('');
  for (const a of document.querySelectorAll('#areas a')) {
    if (a.hash === '#' + area) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  $('#watchPanel').hidden = $('#sources').hidden = area !== 'watch';
  $('#personal').hidden = $('#connections').hidden = area === 'watch';
  window.scrollTo(0, 0);
  if (area !== 'watch') {
    ++requestID;
    clearTimeout(refreshTimer);
    state = lastSent = null;
    $('#search').value = '';
    $('#status').replaceChildren();
    $('#notice').replaceChildren();
    $('#summary').replaceChildren();
    $('#tools').hidden = $('#kinds').hidden = $('#shelfTools').hidden = true;
    content.replaceChildren();
    personal.visit(area, tab);
    return;
  }
  personal.leave();
  page = Object.hasOwn(pages, name) ? name : 'watch';
  reviewId = page === 'matches' && tab === 'title' ? history.state?.review || 'missing' : null;
  lastSent = null;
  const nextKind = page === 'discover' && ['movie', 'series'].includes(tab) ? tab : '';
  if (kind !== nextKind) $('#search').value = '';
  kind = nextKind;
  const search = $('#search');
  search.placeholder = kind ? 'Search chart by title, year or genre' : 'Search titles and aliases';
  search.setAttribute('aria-label', search.placeholder);
  if (page === 'history' && state?.pending && !unconfirmedHash) $('#notice').replaceChildren();
  filter = ['aired', 'next'].includes(tab) ? tab : 'popular';
  for (const a of document.querySelectorAll('#watchTabs a')) {
    if (a.hash === '#' + page) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  $('#heading').textContent = pages[page][0];
  $('#caption').textContent = kind
    ? 'Save a title from the chart or add your own. Manage automatic release checks in Watchlist.'
    : pages[page][1];
  if (previous !== area) {
    $('#notice').replaceChildren();
    $('#status').textContent = 'Opening your library…';
    load();
    scheduleRefresh(5000);
  } else render();
}
$('#sources').onclick = sources;
$('#close').onclick = () => dialog.close();
dialog.onclose = () => $('#detail').replaceChildren();
$('#search').oninput = render;
for (const b of document.querySelectorAll('[data-filter]')) b.onclick = () => location.hash = 'discover/' + b.dataset.filter;
window.addEventListener('hashchange', route);
route();
function scheduleRefresh(delay) {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refresh, delay);
}
async function refresh() {
  if (area !== 'watch') return;
  if (!document.hidden && !dialog.open && !writing && !content.contains(document.activeElement) &&
      !content.querySelector('details[open]')) await load(null, null, true);
  const waiting = state?.connected && ['movie', 'series', 'films', 'episodes'].some(key => {
    const source = state.sources[key];
    return source.active && !source.checked && !source.failed;
  });
  scheduleRefresh(waiting ? 3000 : state && !state.pause && !state.pending ? 60000 : 10000);
}
