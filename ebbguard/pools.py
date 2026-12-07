from collections import OrderedDict

from .capacity import slots_at
from .clock import Phase


class Pool:
    def __init__(self, spec, waiting_limit, clock, observations, controller):
        self.spec = spec
        self.key = spec['key']
        self.waiting_limit = waiting_limit
        self.clock = clock
        self.observations = observations
        self.controller = controller
        self.waiting = OrderedDict()
        self.busy = 0

    @property
    def slots(self):
        return slots_at(self.spec, self.clock.now)

    def supply_changed(self):
        self.observations.event('capacity', pool=self.key, slots=self.slots, busy=self.busy)

    def enqueue(self, attempt):
        self.waiting[attempt.identity] = attempt
        attempt.waiting_in = self.key
        self.observations.event('queued', attempt=attempt, pool=self.key)

    def cancel(self, attempt):
        self.waiting.pop(attempt.identity)
        attempt.waiting_in = None
        self.observations.event('dequeued', attempt=attempt, pool=self.key)

    def settle(self):
        while self.waiting and self.busy < self.slots:
            _, attempt = self.waiting.popitem(last=False)
            attempt.waiting_in = None
            start = self.clock.now
            finish = start + attempt.request.spec['work'][attempt.stage]
            self.busy += 1
            self.observations.event('started', attempt=attempt, pool=self.key, finish=finish)
            if self.controller.writes is not None:
                self.controller.writes.stage_started(attempt)
            self.clock.schedule(finish, Phase.COMPLETE, attempt.identity, self.complete, attempt, start)
        rejected = list(self.waiting.values())[self.waiting_limit:]
        for attempt in rejected:
            self.waiting.pop(attempt.identity)
            attempt.waiting_in = None
            self.observations.event('rejected', attempt=attempt, pool=self.key)
            self.controller.failure(attempt, 'queue_full')
        self.observations.sample(self)

    def complete(self, attempt, start):
        self.busy -= 1
        self.observations.hold(self.key, attempt, start)
        self.observations.event('completed_stage', attempt=attempt, pool=self.key,
                                detached=attempt.result != 'open')
        self.controller.stage_finished(attempt)
