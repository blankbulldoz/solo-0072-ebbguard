from collections import OrderedDict

from .capacity import slots_at
from .clock import Phase


class Pool:
    def __init__(self, spec, waiting_limit, clock, observations, controller, protection=None):
        self.spec = spec
        self.key = spec['key']
        self.waiting_limit = waiting_limit
        self.clock = clock
        self.observations = observations
        self.controller = controller
        # protection 为 None 时严格走原有单队列 FIFO 口径；否则启用保护/保留/借槽调度。
        self.protection = protection
        self.waiting = OrderedDict()
        self.p_wait = OrderedDict()
        self.n_wait = OrderedDict()
        # 每次在途阶段占用的车道：reserve-p（保护占保留槽）、common（普通容量）、
        # reserve-borrow（普通任务借用保留槽）。键为尝试身份，完成时摘除。
        self.running = {}
        self.busy = 0
        self.stats = {
            'protected_class': protection['class'] if protection else None,
            'quota_configured': protection['reserve'] if protection else None,
            'quota_effective_last': None,
            'quota_effective_min': None,
            'protected_starts': 0,
            'common_starts': 0,
            'borrow_starts': 0,
            'borrows_granted': 0,
            'borrows_denied': {},
        }
        observations.reservation_stats[self.key] = self.stats

    @property
    def slots(self):
        return slots_at(self.spec, self.clock.now)

    @property
    def effective_quota(self):
        """保留配额按当前容量封顶：降容窗内以当前槽位数为上限。"""
        if self.protection is None:
            return 0
        return min(self.protection['reserve'], self.slots)

    def supply_changed(self):
        self.observations.event('capacity', pool=self.key, slots=self.slots, busy=self.busy)

    def enqueue(self, attempt):
        self.waiting[attempt.identity] = attempt
        attempt.waiting_in = self.key
        if self.protection is not None:
            queue = (self.p_wait if attempt.request.spec['class'] == self.protection['class']
                     else self.n_wait)
            queue[attempt.identity] = attempt
        self.observations.event('queued', attempt=attempt, pool=self.key)

    def cancel(self, attempt):
        self._discard_waiting(attempt.identity)
        attempt.waiting_in = None
        self.observations.event('dequeued', attempt=attempt, pool=self.key)

    def _discard_waiting(self, identity):
        self.waiting.pop(identity, None)
        self.p_wait.pop(identity, None)
        self.n_wait.pop(identity, None)

    def settle(self):
        if self.protection is None:
            self._settle_fifo()
        else:
            self._settle_reserved()
        self._reject_overflow()
        self.observations.sample(self)

    def _settle_fifo(self):
        # 与历史口径逐行一致：单队列、按入队先后、空槽即分派。
        while self.waiting and self.busy < self.slots:
            _, attempt = self.waiting.popitem(last=False)
            attempt.waiting_in = None
            start = self.clock.now
            finish = start + attempt.request.spec['work'][attempt.stage]
            self.busy += 1
            self.observations.event('started', attempt=attempt, pool=self.key, finish=finish)
            self.clock.schedule(finish, Phase.COMPLETE, attempt.identity, self.complete,
                                attempt, start)

    def _settle_reserved(self):
        quota = self.effective_quota
        self.stats['quota_effective_last'] = quota
        lowest = self.stats['quota_effective_min']
        self.stats['quota_effective_min'] = quota if lowest is None else min(lowest, quota)
        capacity = self.slots
        free = capacity - self.busy

        # 第一波：保护队列优先。同拍交割或降容后腾出的容量先补给等待的保护类，
        # 直到保留槽上的保护占用达到配额，或保护队列无人等待；在途借用不抢占。
        while self.p_wait and free > 0 and self._lane_count('reserve-p') < quota:
            _, attempt = self.p_wait.popitem(last=False)
            self.waiting.pop(attempt.identity, None)
            self._start(attempt, 'reserve-p', quota)
            free -= 1

        # 配额已满而保护仍在等待时，保护类可使用普通（非保留）容量。
        while self.p_wait and free > 0:
            _, attempt = self.p_wait.popitem(last=False)
            self.waiting.pop(attempt.identity, None)
            self._start(attempt, 'common', quota)
            free -= 1

        if not self.n_wait:
            return

        # 保护队列为空：普通队列内部保持原入队先后，先用普通容量。
        common_capacity = capacity - quota
        while self.n_wait and free > 0 and self._lane_count('common') < common_capacity:
            _, attempt = self.n_wait.popitem(last=False)
            self.waiting.pop(attempt.identity, None)
            self._start(attempt, 'common', quota)
            free -= 1

        # 普通容量用尽后，队首普通任务才可按借用条件使用空着的保留槽。
        while self.n_wait and free > 0:
            identity, attempt = next(iter(self.n_wait.items()))
            reserve_occupied = (self._lane_count('reserve-p')
                                + self._lane_count('reserve-borrow'))
            if reserve_occupied >= quota:
                break
            decision = self._borrow_decision(attempt)
            if decision is None:
                # 队首不符合借用条件：保留槽本拍空置，不跳过队首，普通队列次序不变。
                break
            facts = decision
            self.n_wait.pop(identity)
            self.waiting.pop(identity, None)
            self._start(attempt, 'reserve-borrow', quota, borrow=facts)
            self.stats['borrows_granted'] += 1
            free -= 1

    def _reject_overflow(self):
        rejected = list(self.waiting.values())[self.waiting_limit:]
        for attempt in rejected:
            self._discard_waiting(attempt.identity)
            attempt.waiting_in = None
            self.observations.event('rejected', attempt=attempt, pool=self.key)
            self.controller.failure(attempt, 'queue_full')

    def _lane_count(self, lane):
        return sum(1 for seat in self.running.values() if seat['lane'] == lane)

    def _borrow_decision(self, attempt):
        """借用双闸：单次借用时长上限；下一拍保护到达的额外等待上限。

        通过时返回写入 started 事件的借用事实；不通过时发 borrow_denied 并返回 None。
        """
        cfg = self.protection
        work = attempt.request.spec['work'][attempt.stage]
        finish = self.clock.now + work

        max_borrow = cfg.get('max_borrow_ms')
        if max_borrow is not None and work > max_borrow:
            self._deny_borrow(attempt, 'borrow_duration', duration=work, finish=finish,
                              next_tick=None, risk_ms=None, limit_ms=max_borrow)
            return None

        limit = cfg.get('max_extra_wait_ms')
        next_tick = self.clock.next_at
        # 下一拍若来保护请求：本借用占槽到 finish。若下一拍早于释放，保护请求相对
        # “保留槽未借出”的口径额外等待 finish - next_tick；下一拍不早于释放（例如
        # 下一拍就是本借用的完成拍，同拍先交割后到达）则额外等待为 0。
        risk = 0 if next_tick is None else max(0, finish - next_tick)
        if limit is not None and risk > limit:
            self._deny_borrow(attempt, 'protected_wait_risk', duration=work, finish=finish,
                              next_tick=next_tick, risk_ms=risk, limit_ms=limit)
            return None

        return {'duration': work, 'finish': finish, 'next_tick': next_tick,
                'risk_ms': risk, 'max_borrow_ms': max_borrow,
                'max_extra_wait_ms': limit}

    def _deny_borrow(self, attempt, reason, **facts):
        counts = self.stats['borrows_denied']
        counts[reason] = counts.get(reason, 0) + 1
        self.observations.event('borrow_denied', attempt=attempt, pool=self.key,
                                reason=reason, **facts)

    def _start(self, attempt, lane, quota, borrow=None):
        start = self.clock.now
        finish = start + attempt.request.spec['work'][attempt.stage]
        self.busy += 1
        self.running[attempt.identity] = {'lane': lane, 'start': start, 'finish': finish}
        if lane == 'reserve-p':
            self.stats['protected_starts'] += 1
        elif lane == 'common':
            self.stats['common_starts'] += 1
        elif lane == 'reserve-borrow':
            self.stats['borrow_starts'] += 1
        details = {'lane': lane, 'quota': quota}
        if borrow is not None:
            details['borrow'] = borrow
        self.observations.event('started', attempt=attempt, pool=self.key,
                                finish=finish, **details)
        self.clock.schedule(finish, Phase.COMPLETE, attempt.identity, self.complete,
                            attempt, start)

    def complete(self, attempt, start):
        self.busy -= 1
        self.running.pop(attempt.identity, None)
        self.observations.hold(self.key, attempt, start)
        self.observations.event('completed_stage', attempt=attempt, pool=self.key,
                                detached=attempt.result != 'open')
        self.controller.stage_finished(attempt)
