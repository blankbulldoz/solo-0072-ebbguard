from .clock import Phase
from .lifecycle import Attempt


class Attempts:
    def __init__(self, clock, observations, writes=None):
        self.clock = clock
        self.observations = observations
        self.writes = writes
        self.pools = {}

    def arrive(self, request):
        self.observations.event('arrival', request=request)
        self.clock.schedule(request.deadline, Phase.DEADLINE, request.order, self.deadline, request)
        self.begin(request)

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
        self.route(attempt)

    def route(self, attempt):
        """把尝试送入下一阶段；写入阶段先经过同键操作登记处。"""
        decision = self.writes.intercept(attempt) if self.writes is not None else None
        if decision == 'wait':
            return
        if decision == 'busy':
            self.failure(attempt, 'write_busy')
            return
        if decision == 'reuse':
            self.end_attempt(attempt, 'ok')
            self.end_request(attempt.request, 'ok')
            return
        self.pools[attempt.pool].enqueue(attempt)

    def share_commit(self, attempt, entry):
        self.end_attempt(attempt, 'ok')
        self.end_request(attempt.request, 'ok')

    def stage_finished(self, attempt):
        request = attempt.request
        if attempt.commit_stage:
            # 副作用阶段完成即提交；即使发起尝试已经超时，提交仍然成立。
            self.writes.stage_finished(attempt)
            return
        if attempt.result != 'open':
            return
        if attempt.stage + 1 == len(request.kind['route']):
            self.end_attempt(attempt, 'ok')
            self.end_request(request, 'ok')
            return
        attempt.stage += 1
        self.route(attempt)

    def failure(self, attempt, reason):
        if attempt.result != 'open':
            return
        request = attempt.request
        self.end_attempt(attempt, reason)
        retry_at = self.clock.now + request.retry['backoff']
        if attempt.number < request.retry['limit'] and retry_at < request.deadline:
            self.observations.event('retry_scheduled', attempt=attempt, due=retry_at)
            self.clock.schedule(retry_at, Phase.ARRIVAL, (request.key, request.occ, attempt.number + 1),
                                self.begin, request)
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
        if self.writes is not None:
            self.writes.attempt_ended(attempt)

    def end_request(self, request, result):
        request.result = result
        request.ended = self.clock.now
        self.observations.event('request_ended', request=request, result=result)
