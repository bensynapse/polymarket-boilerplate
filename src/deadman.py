"""Three-layer dead-man switch for unattended bots.

Layer 1 — SERVER heartbeat (strongest; survives power loss): a thread
beats the CLOB v2 heartbeat contract every ~4s. If your process dies OR
your main loop stalls, beats stop and the EXCHANGE cancels all your
orders within ~15s. The thread deliberately stops beating when the main
loop goes stale, so a hung-but-alive process is also covered.

Layer 2 — cron watchdog (belt): a separate process checks a heartbeat
FILE's mtime and calls cancel_all via the API when stale. Beat the file
per unit of PROGRESS (e.g. per market processed), not per completed
loop — a slow loop is not a dead loop.

Layer 3 — in-process: try/finally cancel_all around your run loop.

Run the drill before trusting any of it: kill -9 your bot and watch the
orders disappear from the public book.
"""
import os
import threading
import time


class Deadman:
    def __init__(self, venue, heartbeat_file="state/heartbeat",
                 main_stale_s=60.0, period_s=4.0):
        self.venue = venue
        self.file = heartbeat_file
        self.main_alive = time.time()
        self.stale = main_stale_s
        self.period = period_s
        self._stop = False

    def start(self):
        os.makedirs(os.path.dirname(self.file) or ".", exist_ok=True)
        threading.Thread(target=self._server_loop, daemon=True).start()

    def beat(self):
        """Call this from your main loop, per unit of progress."""
        self.main_alive = time.time()
        with open(self.file, "a"):
            os.utime(self.file)

    def stop(self):
        self._stop = True

    def _server_loop(self):
        hid = ""
        while not self._stop:
            if time.time() - self.main_alive > self.stale:
                # main loop hung: stop beating ON PURPOSE -> server cancels
                return
            try:
                hid = self.venue.heartbeat(hid)
            except Exception:
                pass   # failed beats fail SAFE: server cancels our orders
            time.sleep(self.period)
