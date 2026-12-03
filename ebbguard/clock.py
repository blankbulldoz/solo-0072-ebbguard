from enum import IntEnum
from heapq import heappop, heappush
from itertools import count


class Phase(IntEnum):
    COMPLETE = 0
    DEADLINE = 1
    TIMEOUT = 2
    SUPPLY = 3
    ARRIVAL = 4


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
