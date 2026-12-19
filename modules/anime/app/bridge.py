"""The VPN-side adapter accepts fixed provider reads and one hash at a time."""
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
import time

import bridge_client
import chapters
import film_feed
import ipc
import queue_client
import show_feed
import sources


def vpn_ready():
    try:
        with closing(HTTPConnection('127.0.0.1', 9999, timeout=2)) as client:
            client.request('GET', '/')
            return client.getresponse().status == 200
    except (OSError, HTTPException):
        return False


def dispatch(request):
    action = request.pop('action')
    if not vpn_ready():
        raise sources.SourceError()
    if action == 'ready' and not request:
        return True
    if action == 'releases' and not request:
        return sources.releases()
    if action == 'films' and not request:
        return film_feed.latest()
    if action == 'episodes' and not request:
        return show_feed.latest()
    if action == 'chapters' and set(request) == {'url'}:
        return chapters.latest(request['url'])
    if action == 'screen' and set(request) == {'kind'} and request['kind'] in ('movie', 'series'):
        return sources.screen(request['kind'])
    if action in ('add', 'listed'):
        digest = request.pop('digest', None)
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{40}', digest):
            raise ValueError()
        if action == 'listed':
            if request:
                raise ValueError()
            return queue_client.listed(digest)
        if request == {'category': 'movie'}:
            queue_client.add(digest, category='movie')
        elif not request or request == {'category': 'tv'}:
            queue_client.add(digest)
        else:
            raise ValueError()
        return True
    now = request.get('now')
    if type(now) is not int or abs(time.time() - now) > 300:
        raise ValueError()
    if action == 'catalog' and set(request) == {'now'}:
        return sources.catalog(now)
    if action == 'week' and set(request) == {'now', 'offset', 'token'}:
        offset = request['offset']
        if type(offset) is int and offset in (-1, 0, 1):
            return sources.subs(request['token'], now, offsets=(offset,))
    raise ValueError()


_QUEUE = threading.Lock()


def bounded_call(data):
    # A process deadline also bounds getaddrinfo and slow, continuous replies.
    # Send the optional token only on stdin. No request content enters argv.
    request = json.loads(data)
    if not isinstance(request, dict) or not isinstance(request.get('action'), str):
        raise ValueError()
    action = request['action']
    budget = ipc.BUDGET[action]
    # Never delay a second add until after its caller has timed out.
    queue = action in ('listed', 'add')
    if queue and not _QUEUE.acquire(blocking=False):
        raise ValueError()
    try:
        return subprocess.run([sys.executable, '-B', __file__, '--worker'], input=data,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=budget, check=True).stdout
    finally:
        if queue:
            _QUEUE.release()


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        data = self.rfile.readline(ipc.REQUEST_LIMIT + 1)
        if data.endswith(b'\n') and len(data) <= ipc.REQUEST_LIMIT:
            try:
                self.wfile.write(bounded_call(data))
            except (ValueError, KeyError, RecursionError, OSError, subprocess.SubprocessError):
                pass  # Close without reporting provider errors or partial results.


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:] == ['--health']:
        sys.exit(0 if bridge_client.vpn_ready() else 1)
    if sys.argv[1:] == ['--worker']:
        reply = dispatch(json.loads(sys.stdin.buffer.read(ipc.REQUEST_LIMIT)))
        payload = json.dumps(reply, separators=(',', ':'), ensure_ascii=False).encode()
        if len(payload) <= ipc.REPLY_LIMIT:
            sys.stdout.buffer.write(payload)
        sys.exit()
    with ipc.PrivateServer(ipc.RPC, Handler) as server:
        server.serve_forever()
