"""Linux peer credentials plus separate, private socket mounts for each caller."""
from pathlib import Path
import os
import socket
import socketserver
import stat
import struct
import threading

WEB = '/web/owner.sock'
RPC = '/rpc/bridge.sock'
REQUEST_LIMIT = 8192
REPLY_LIMIT = 12 * 1024 * 1024
# The wall clock limit includes DNS lookup, pagination, reads and parsing.
BUDGET = {'ready': 3, 'catalog': 75, 'releases': 20, 'week': 20, 'screen': 12,
          'films': 12, 'episodes': 12, 'chapters': 12, 'listed': 10, 'add': 15}


def same_user(sock):
    if hasattr(socket, 'SO_PEERCRED'):
        _, uid, _ = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        return uid == os.getuid()
    return False  # The Linux container must provide peer credentials.


def connect(path, timeout):
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        conn.settimeout(timeout)
        conn.connect(path)
        if not same_user(conn):
            raise PermissionError()
        return conn
    except OSError:
        conn.close()
        raise


class PrivateServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def __init__(self, path, handler):
        self.slots = threading.BoundedSemaphore(12)
        address = Path(path)
        try:
            metadata = address.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISSOCK(metadata.st_mode) or metadata.st_uid != os.getuid():
                raise PermissionError()
            address.unlink()
        super().__init__(str(path), handler)
        os.chmod(path, 0o600)

    def verify_request(self, request, client_address):
        request.settimeout(10)
        return same_user(request)

    def process_request(self, request, client_address):
        if self.slots.acquire(blocking=False):
            super().process_request(request, client_address)
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        # No request details, provider data or credentials in tracebacks.
        pass
