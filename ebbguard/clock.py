from enum import IntEnum
from heapq import heappop, heappush
from itertools import count


class Phase(IntEnum):
    COMPLETE = 0
    EXPIRY = 1
    DEADLINE = 2
    TIMEOUT = 3
    SUPPLY = 4
    ARRIVAL = 5


class Clock:
    def __init__(self):
        self.now = 0
        self._pending = []
        self._serial = count()

    def schedule(self, at, phase, order, action, *args):
        heappush(self._pending, (at, phase, order, next(self._serial), action, args))

    def ticks(self):
        while self._pending:
            self.now = self._pending[0][0]
            while self._pending and self._pending[0][0] == self.now:
                _, _, _, _, action, args = heappop(self._pending)
                action(*args)
            yield self.now
