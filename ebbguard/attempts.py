from .clock import Phase
from .lifecycle import Attempt


class Attempts:
    def __init__(self, clock, observations):
        self.clock = clock
        self.observations = observations
        self.pools = {}

    def arrive(self, request):
        self.observations.event('arrival', request=request)
        self.clock.schedule(request.deadline, Phase.DEADLINE, (request.key,), self.deadline, request)
        self.begin(request)

    def block_entry(self, request, entry=None):
        """入口档位拦截：计入原始分母，但不产生任何尝试。"""
        entry = entry or {}
        request.result = 'entry_blocked'
        request.ended = self.clock.now
        self.observations.event('entry_blocked', request=request,
                                window=entry.get('window'), rank=entry.get('rank'))

    def begin(self, request):
        if request.result != 'open':
            return
        now = self.clock.now
        attempt = Attempt(request, len(request.attempts) + 1, now)
        request.attempts.append(attempt)
        self.observations.event('attempt', attempt=attempt)
        at = now + request.retry['timeout']
        if at < request.deadline:
            self.clock.schedule(at, Phase.TIMEOUT, attempt.identity, self.failure, attempt, 'attempt_timeout')
        self.pools[attempt.pool].enqueue(attempt)

    def stage_finished(self, attempt):
        if attempt.result != 'open':
            return
        request = attempt.request
        if attempt.stage + 1 == len(request.kind['route']):
            self.end_attempt(attempt, 'ok')
            self.end_request(request, 'ok')
        else:
            attempt.stage += 1
            self.pools[attempt.pool].enqueue(attempt)

    def failure(self, attempt, reason):
        if attempt.result != 'open':
            return
        request = attempt.request
        self.end_attempt(attempt, reason)
        retry_at = self.clock.now + request.retry['backoff']
        if attempt.number < request.retry['limit'] and retry_at < request.deadline:
            self.observations.event('retry_scheduled', attempt=attempt, due=retry_at)
            self.clock.schedule(retry_at, Phase.ARRIVAL, (request.key, attempt.number + 1), self.begin, request)
        else:
            self.end_request(request, reason)

    def deadline(self, request):
        if request.result != 'open':
            return
        for attempt in request.attempts:
            if attempt.result == 'open':
                self.end_attempt(attempt, 'deadline')
        self.end_request(request, 'deadline')

    def end_attempt(self, attempt, result):
        attempt.result = result
        attempt.ended = self.clock.now
        if attempt.waiting_in is not None:
            self.pools[attempt.waiting_in].cancel(attempt)
        self.observations.event('attempt_ended', attempt=attempt, result=result)

    def end_request(self, request, result):
        request.result = result
        request.ended = self.clock.now
        self.observations.event('request_ended', request=request, result=result)
