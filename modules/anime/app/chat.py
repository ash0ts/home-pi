"""Allow one plain-text conversation request to a local, same-UID Unix socket."""
from http.client import HTTPConnection, HTTPException
import json
import threading

import ipc
from library import Problem

SOCKET = '/web/chat/llama.sock'
UNAVAILABLE = 'Private chat is unavailable. Check the optional model on your Pi.'
INSTRUCTION = ('Give a short, practical answer. You cannot open links, see personal data '
               'or perform actions. If unsure, say so.')


def available():
    connection = HTTPConnection('localhost', timeout=2)
    try:
        connection.sock = ipc.connect(SOCKET, 2)
        connection.request('GET', '/health')
        with connection.getresponse() as response:
            return response.status == 200 and json.loads(response.read(257)) == {'status': 'ok'}
    except (OSError, HTTPException, ValueError, RecursionError):
        return False
    finally:
        connection.close()


def messages(payload):
    if payload.keys() != {'messages'}:
        raise ValueError()
    rows = payload['messages']
    if not isinstance(rows, list) or len(rows) not in (1, 3, 5):
        raise ValueError()
    size = 0
    for n, row in enumerate(rows):
        if (not isinstance(row, dict) or set(row) != {'role', 'content'}
                or row['role'] != ('assistant' if n % 2 else 'user')
                or not isinstance(row['content'], str) or not row['content'].strip()
                or '\x00' in row['content']):
            raise ValueError()
        size += len(row['content'].encode())
    # Bound even a worst-case single token per input byte. Leave room for
    # the chat template, system instruction and 256 generated tokens.
    if size > 1300:
        raise Problem('Shorten your message or start a new chat.')
    return [{'role': 'system', 'content': INSTRUCTION}, *rows]


class Chat:
    def __init__(self):
        self.slot = threading.Lock()

    def answer(self, payload):
        body = json.dumps(dict(model='home-pi', messages=messages(payload), max_tokens=256,
                               temperature=0.4, stream=False, cache_prompt=False)).encode()
        if not self.slot.acquire(blocking=False):
            raise Problem('Your Pi is answering another message. Try again in a moment.')
        try:
            connection = HTTPConnection('localhost', timeout=75)
            try:
                # Never use HTTPConnection.connect() or follow redirects. No
                # model URL, tools, files or sampling flags come from the phone.
                connection.sock = ipc.connect(SOCKET, 75)
                connection.request('POST', '/v1/chat/completions', body, {'Content-Type': 'application/json'})
                with connection.getresponse() as response:
                    if response.status != 200:
                        raise ValueError()
                    data = response.read(32769)
                    if len(data) > 32768:
                        raise ValueError()
                    choice = json.loads(data.decode())['choices'][0]
                    text = choice['message']['content']
                    if not isinstance(text, str) or not text.strip() or len(text.encode()) > 8192:
                        raise ValueError()
                    return {'answer': text.strip(), 'truncated': choice.get('finish_reason') == 'length'}
            finally:
                connection.close()
        except (OSError, HTTPException, KeyError, IndexError, TypeError, ValueError, RecursionError):
            raise Problem(UNAVAILABLE) from None
        finally:
            self.slot.release()
