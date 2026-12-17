"""Per-pane output subscriptions and input ownership on the event loop."""

import asyncio


class PaneConnections:
    """Serialize attach, focus and detach under the pane input gate."""

    def __init__(self):
        self._clients = set()
        self._owner = None

    @property
    def owner(self):
        return self._owner

    def __contains__(self, queue):
        return queue in self._clients

    def subscribe(self, queue):
        self._clients.add(queue)

    def attach(self, queue, *, exited=False):
        initial = self._owner is None and not exited
        queue.put_nowait(("owner", initial))
        self.subscribe(queue)
        if initial:
            self._owner = queue

    def detach(self, queue):
        if self._owner is queue:
            self._owner = None
        self._clients.discard(queue)

    def send(self, queue, item):
        if queue not in self._clients:
            return False
        try:
            queue.put_nowait(item)
            return True
        except asyncio.QueueFull:
            # A partial stream is unusable. Release ownership and force a replay.
            self.detach(queue)
            while not queue.empty():
                queue.get_nowait()
            queue.put_nowait(("close", None))
            return False

    def focus(self, queue):
        if self.send(queue, ("owner", True)):
            self._owner = queue
            for peer in self._clients - {queue}:
                self.send(peer, ("owner", False))

    def broadcast(self, kind, value):
        for queue in tuple(self._clients):
            self.send(queue, (kind, value))
