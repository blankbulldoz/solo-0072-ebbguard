from .clock import Phase
from .lifecycle import Attempt


class Attempts:
    def __init__(self, clock, observations, gates=None):
        self.clock = clock
        self.observations = observations
        self.pools = {}
        # 入口池 -> 共享额度闸门；为空时重试沿用原有固定退避路径。
        self.gates = gates or {}

    def arrive(self, request):
        self.observations.event('arrival', request=request)
        self.clock.schedule(request.deadline, Phase.DEADLINE, (request.key,), self.deadline, request)
        self.begin(request)

    def begin(self, request):
        if request.result != 'open':
            return
        now = self.clock.now
        attempt = Attempt(request, len(request.attempts) + 1, now)
        request.attempts.append(attempt)
        request.quota_entry = None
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
        if attempt.number >= request.retry['limit'] or retry_at >= request.deadline:
            self.end_request(request, reason)
            return
        gate = self.gates.get(request.kind['route'][0])
        if gate is None:
            # 旧策略：固定退避后直接开新尝试。
            self.observations.event('retry_scheduled', attempt=attempt, due=retry_at)
            self.clock.schedule(retry_at, Phase.ARRIVAL, (request.key, attempt.number + 1),
                                self.begin, request)
            return
        # 新策略：退避结束后先申请共享额度，授予后才开新尝试。
        self.observations.event('retry_scheduled', attempt=attempt, due=retry_at)
        self.clock.schedule(retry_at, Phase.ARRIVAL, (request.key, attempt.number + 1),
                            self._apply_quota, request, gate)

    def _apply_quota(self, request, gate):
        if request.result != 'open':
            return
        ready_at = self.clock.now
        if ready_at >= request.deadline:
            self.end_request(request, 'deadline')
            return
        entry = gate.request_quota(request, request.spec['class'], ready_at, request.deadline)
        request.quota_entry = entry
        # 同拍立即授予时由闸门 on_grant 回调统一启动，这里只负责登记等待。

    def on_quota_granted(self, request):
        if request.result != 'open':
            return
        request.quota_entry = None
        self.begin(request)

    def on_quota_expired(self, request):
        if request.result != 'open':
            return
        request.quota_entry = None
        self.end_request(request, 'quota_expired')

    def deadline(self, request):
        if request.result != 'open':
            return
        gate = self.gates.get(request.kind['route'][0])
        if gate is not None and request.quota_entry is not None:
            gate.cancel(request)
            request.quota_entry = None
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
        request.quota_entry = None
        self.observations.event('request_ended', request=request, result=result)
