"""Single-instance toggle transport, independent of D-Bus application names."""
import fcntl
import os
from pathlib import Path
import socket

class Instance:
    def __init__(self):
        runtime = os.environ.get('XDG_RUNTIME_DIR')
        if not runtime:
            raise RuntimeError('XDG_RUNTIME_DIR is unset. Start the launcher inside Hyprland.')
        directory = Path(runtime) / 'caelestia-app-grid'
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.stat().st_uid != os.getuid():
            raise RuntimeError('The IPC directory belongs to another user.')
        self.path = directory / 'toggle.sock'
        self.guard = (directory / 'instance.lock').open('a+')
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.owner = False

    def claim_or_toggle(self):
        # Keep the lock for the server lifetime; clients never remove its socket.
        try:
            fcntl.flock(self.guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # The owner may still be binding its socket after acquiring the lock.
            import time
            for attempt in range(20):
                try:
                    self.socket.sendto(b'toggle', str(self.path))
                    return False
                except (FileNotFoundError, ConnectionRefusedError):
                    time.sleep(0.05)
            raise RuntimeError('The launcher is not responding. Run bin/restart-and-check.')
        self.path.unlink(missing_ok=True)
        self.socket.bind(str(self.path))
        self.socket.setblocking(False)
        self.owner = True
        return True

    def watch(self, GLib, callback):
        def receive(*_):
            try:
                if self.socket.recv(32) == b'toggle': callback()
            except BlockingIOError:
                pass
            return True
        return GLib.io_add_watch(self.socket.fileno(), GLib.IO_IN, receive)

    def close(self):
        self.socket.close()
        if self.owner: self.path.unlink(missing_ok=True)
        self.guard.close()
