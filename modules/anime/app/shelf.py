"""Private movie and TV watchlist. No provider requests or queue side effects."""
import hashlib
import re
import unicodedata

from screen_match import identify, parse_magnet, title_key

KINDS = ('movie', 'series')
EDITS = ('save_title', 'remove_title', 'import', 'discard')


def _key(kind, title, year):
    # Manual and chart entries for the same title must have the same identity,
    # even after removal, a catalog rotation or an owner restart.
    name = title_key(title)
    if not name:
        raise ValueError('Enter the title as written in the release.')
    return kind + ':' + hashlib.sha256(f'{year}:{name}'.encode()).hexdigest()[:24]


def chart(rows):
    """Hide collisions instead of assigning a watchlist entry to the wrong film."""
    unique = {}
    for row in rows:
        if not title_key(row['title']):
            continue
        key = _key(row['kind'], row['title'], row['year'])
        unique[key] = None if key in unique else dict(row, key=key)
    return [row for row in unique.values() if row]


def preview(item):
    return {k: v for k, v in item.items() if k not in ('description', 'schedule', 'date_overflow')}


def _save_title(shelf, request, catalogs):
    kind = request.get('kind')
    if kind not in KINDS:
        raise ValueError('Choose Movies or TV shows.')
    if 'catalog' in request:
        # Bind the save to the exact chart entry displayed to the owner.
        item = next((row for row in catalogs[kind] if row['id'] == request['catalog']), None)
        if not item or item['key'] != request.get('key'):
            raise ValueError('This chart has changed. Reopen the title and try again.')
        title, year = item['title'], item['year']
    else:
        title, year = request.get('title'), request.get('year')
        if not isinstance(title, str) or not title.isprintable() or not 1 <= len(title.strip()) <= 160:
            raise ValueError('Enter a title up to 160 characters.')
        if re.search(r'://|magnet:|urn:btih:|www\.|%[0-9a-f]{2}', unicodedata.normalize('NFKC', title), re.I):
            raise ValueError('Enter the title here. Paste links only in Add magnets.')
        if type(year) is not int or not 1870 <= year <= 2100:
            raise ValueError('Enter the release or premiere year.')
        title = title.strip()
    key = _key(kind, title, year)
    if key in shelf:
        raise ValueError('This title is already on your watchlist.')
    if len(shelf) >= 200:
        raise ValueError('Remove a title before saving another. Your watchlist holds 200.')
    shelf[key] = dict(title=title, year=year, kind=kind)
    if 'catalog' in request:
        shelf[key]['imdb'] = item['id']


def slot_key(row):
    return row['id'], row.get('season', 0), row['episode']


def reserved(data):
    rows = list(data['history'])
    if data.get('pending'):
        rows.append(data['pending'])
    return {r['hash'] for r in rows}, {slot_key(r) for r in rows}


def _import(data, request):
    text, name = request.get('magnets'), request.get('name', '')
    if not isinstance(text, str) or not isinstance(name, str) or len(text) > 6144:
        raise ValueError('Paste up to 6,144 characters of magnet links at a time.')
    links = [line.strip() for line in text.split('\n') if line.strip()]
    if not 1 <= len(links) <= 25 or len(links) > 1 and name:
        raise ValueError('Use 1–25 links, one per line. A filename applies to one link only.')
    digests, slots = reserved(data)
    digests.update(r['hash'] for r in data['imports'])
    for index, link in enumerate(links, 1):
        try:
            release = parse_magnet(link, name)
            slot = identify(release['title'], data['shelf'])
            if request.get('id') is not None and request['id'] != slot['id']:
                raise ValueError('The release does not match this title.')
            if release['hash'] in digests or slot_key(slot) in slots:
                raise ValueError('Already imported or sent. Check Matches and History.')
        except ValueError as error:
            # Both parser errors and messages here are fixed strings.
            raise ValueError(f'Link {index} · {error}') from None
        digests.add(release['hash'])
        data['imports'].append(dict(release, **slot))
    if len(data['imports']) > 200:
        raise ValueError('Review or discard some matches first. You can keep 200 releases.')


def edit(data, request, catalogs):
    """Mutate only the caller's uncommitted copy. Batches succeed or fail together."""
    shelf = data.setdefault('shelf', {})
    imports = data.setdefault('imports', [])
    action = request.get('action')
    if action == 'save_title':
        _save_title(shelf, request, catalogs)
    elif action == 'import':
        _import(data, request)
    elif action == 'remove_title':
        key = request.get('id')
        if not isinstance(key, str) or key not in shelf:
            raise ValueError('Choose a saved movie or show.')
        del shelf[key]
        imports[:] = [r for r in imports if r['id'] != key]
    elif action == 'discard':
        digest = request.get('hash')
        if not any(r['hash'] == digest for r in imports):
            raise ValueError('This release is no longer in Matches.')
        imports[:] = [r for r in imports if r['hash'] != digest]
    else:
        raise ValueError('Unknown watchlist action.')


def _valid(row, shelf):
    # New remakes or normalized-title collisions can invalidate a prior match.
    try:
        return slot_key(identify(row['title'], shelf)) == slot_key(row)
    except ValueError:
        return False


def options(data, review):
    shelf = data.get('shelf', {})
    for row in data.get('imports', []):
        if review.available(row):
            conflict = review.conflicting_import(row)
            reason = ('This hash has conflicting release details. Discard this match and check the source.'
                      if conflict else review.date_hold(row))
            yield dict(row, ambiguous=conflict or not _valid(row, shelf), reason=reason)


def approve(data, request, choices):
    if type(request.get('season')) is not int or type(request.get('episode')) is not int:
        raise ValueError('Check the selected title and episode.')
    row = next((row for row in choices if row['hash'] == request.get('hash')
                and row['id'] == request.get('id') and row['season'] == request['season']
                and row['episode'] == request['episode'] and not row.get('ambiguous')
                and not row.get('reason')), None)
    if not row:
        raise ValueError('This release is unavailable, ambiguous or already sent. Refresh Matches.')
    item = data['shelf'][row['id']]
    entry = dict(item, id=row['id'], season=row['season'], episode=row['episode'],
                 hash=row['hash'], release=row['title'])
    if 'source' in row:
        entry['source'] = row['source']
    return entry


def complete(data, entry):
    # Do this only after confirmation. An uncertain send must remain recoverable.
    if data.get('imports'):
        data['imports'] = [r for r in data['imports'] if r['hash'] != entry['hash']
                           and slot_key(r) != slot_key(entry)]
