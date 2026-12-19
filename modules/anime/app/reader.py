"""Private reader actions. Only an explicit series check may use the VPN bridge."""
import json
import re
import threading
import time

import books
import bridge_client
import chapters
import personal
from library import Problem


FILE = re.compile(r'/books/([a-f0-9]{32})/(layout|download|[1-9][0-9]{0,2})')
PREFIX = 2048


class Reader:
    def __init__(self, directory, saved):
        self.books = books.Books(directory)
        self.saved = saved
        self._upload = threading.Lock()
        self._lookup = threading.Lock()
        self._cache = {}

    def upload(self, stream, length):
        # Fixed metadata prefix keeps filenames and titles out of URLs and
        # headers. Pass only the remaining archive bytes to the bounded store.
        size = length - PREFIX
        if not 0 < size <= books.MAX_UPLOAD:
            raise Problem('Choose a CBZ or ZIP up to 96 MiB.')
        if not self._upload.acquire(blocking=False):
            raise Problem('Another upload is running. Wait for it to finish.')
        try:
            meta = json.loads(stream.read(PREFIX).decode(), object_pairs_hook=personal._unique)
            if not isinstance(meta, dict) or set(meta) != {'title', 'mode'}:
                raise ValueError()
            return self.books.import_book(stream, size, meta['title'], meta['mode'])
        finally:
            self._upload.release()

    def action(self, body):
        action = body.get('action')
        if action == 'progress' and body.keys() == {'action', 'id', 'revision', 'page', 'mode', 'offset'}:
            return self.books.progress(body['id'], body['revision'], body['page'], body['mode'], body['offset'])
        if action == 'remove' and body.keys() == {'action', 'id', 'revision'}:
            self.books.remove(body['id'], body['revision'])
            return {'removed': True}
        if action == 'chapters' and body.keys() == {'action', 'id', 'revision'}:
            return self._chapters(body['id'], body['revision'])
        raise ValueError()

    def _chapters(self, identity, revision):
        saved = self.saved.request()
        if saved['revision'] != revision:
            raise Problem('Your reading list changed. Refresh and select the series again.')
        item = next((i for i in saved['items'] if i['id'] == identity and i['kind'] in ('manga', 'manhwa')), None)
        url = item and chapters.series(item['url'])
        if not url:
            raise Problem('Save a public WEBTOON series list link first.')
        if not self._lookup.acquire(blocking=False):
            raise Problem('Another chapter check is running. Try again shortly.')
        try:
            now = time.monotonic()
            until, response = self._cache.get(url, (0, None))
            if now >= until:
                # Cache failures too, so repeated taps cannot hammer a publisher.
                if len(self._cache) >= 100:
                    del self._cache[next(iter(self._cache))]
                self._cache[url] = (now + 60, None)
                try:
                    rows = bridge_client.chapters(url)
                except bridge_client.SourceError:
                    rows = None
                response = None
                if rows is not None:
                    response = {'checked': int(time.time()), 'episodes': rows}
                    self._cache[url] = (now + 600, response)
            if response is None:
                raise Problem('Feed unavailable. Open the publisher or check the media VPN and try later.')
            return response
        finally:
            self._lookup.release()
