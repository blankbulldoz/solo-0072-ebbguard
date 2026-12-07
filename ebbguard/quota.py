"""共享重试额度闸门。

使用同一入口池的请求类共享一个额度池：按固定节拍补给，余量受上限约束。
首次尝试不经过闸门；只有退避结束、准备再次尝试的请求才申请额度。
申请可以跨批次等待，到调用方期限或「退避结束后最多再等」即失效，
失效不消耗额度。授予遵循逐类轮询的公平规则，并支持告警类优先
使用本拍到期余量的交接策略。
"""
from collections import OrderedDict
from dataclasses import dataclass, field
from itertools import count

from .clock import Phase


# 交接策略：逐类轮询，保证持续有合格请求的类不会长期被排在前面的类饿死。
FAIR = 'fair_round_robin'
# 交接策略：先按公平轮询满足一轮，再把本拍剩余额度优先给告警类；
# 告警类若在当前拍到期，则其失效不占额度，余量留给后续授予。
ALERT_FIRST = 'alert_leftover_first'

POLICIES = (FAIR, ALERT_FIRST)


@dataclass
class Entry:
    """一笔等待中的额度申请，对应一个退避已结束、等待重试的请求。"""
    request: str
    kind: str
    ready_at: int          # 退避结束、进入闸门的时刻
    deadline_at: int       # 调用方期限，到达该拍即失效
    wait_expires_at: int   # 退避结束后最多再等到的时刻
    serial: int
    granted_at: int | None = None
    expired_at: int | None = None
    reason: str | None = None

    @property
    def alive(self):
        return self.granted_at is None and self.expired_at is None

    def expires_at(self):
        return min(self.deadline_at, self.wait_expires_at)


@dataclass
class Ledger:
    """一个补给节拍的仲裁留痕，供轨迹与交接策略复盘。"""
    at: int
    refill: int
    balance_before: int
    balance_after: int
    granted: list = field(default_factory=list)        # (请求, 类, 规则)
    expired: list = field(default_factory=list)        # (请求, 类, 原因)
    deferred: list = field(default_factory=list)       # (请求, 类)
    conflicts: list = field(default_factory=list)      # 规则冲突时的取舍说明


class QuotaGate:
    def __init__(self, spec, class_order, clock, observations, on_expired=None, on_grant=None):
        self.spec = spec
        self.key = spec['pool']
        self.clock = clock
        self.observations = observations
        self.on_expired = on_expired
        self.on_grant = on_grant
        # 轮询游标只在类之间轮转，保证每个持续有合格请求的类都能轮到。
        self.class_order = list(class_order)
        self.cursor = 0
        self._serial = count(1)
        self.balance = spec.get('initial', 0)
        self.entries = OrderedDict()
        # 因调用方期限终结、等待同拍补给仲裁统一留痕的申请。
        self.pending_cancel = set()
        self.cancelled_entries = {}
        self.ledger = []
        self.grants_by_class = {name: 0 for name in class_order}
        period = spec['period_ms']
        first = spec.get('first_at', period)
        for tick in range(first, first + period * spec['ticks'], period):
            clock.schedule(tick, Phase.QUOTA_REFILL, (self.key, tick), self.refill, tick)

    # ---- 申请与失效 -------------------------------------------------

    def request_quota(self, request, kind, ready_at, deadline_at):
        """退避结束后登记申请；授予只发生在后续补给拍，故可跨批等待。"""
        entry = Entry(request.key, kind, ready_at, deadline_at,
                      ready_at + self.spec['max_wait_ms'], next(self._serial))
        self.entries[request.key] = entry
        self.observations.event('quota_waiting', attempt=request.attempts[-1],
                                pool=self.key, ready_at=ready_at,
                                wait_expires_at=entry.wait_expires_at)
        self.clock.schedule(entry.expires_at(), Phase.QUOTA_EXPIRE,
                            (request.key, entry.serial), self.expire, entry)
        return entry

    def expire(self, entry):
        # 陈旧的失效回调（申请已授予或已被撤出）直接忽略。
        if not entry.alive or self.entries.get(entry.request) is not entry:
            return
        entry.expired_at = self.clock.now
        entry.reason = self._expiry_reason(entry, self.clock.now)
        self.entries.pop(entry.request, None)
        self.observations.event('quota_expired', request=entry.request, kind=entry.kind,
                                pool=self.key, reason=entry.reason,
                                ready_at=entry.ready_at, expired_at=entry.expired_at)
        if self.on_expired is not None:
            self.on_expired(entry)

    def cancel(self, request):
        """请求在等待额度期间因调用方期限终结时撤出。

        只做静默登记，不立即发失效事件：若撤出正发生在某个补给拍，
        由该拍仲裁统一记为同拍失效（不占额度），保证轨迹顺序为
        补给 → 同拍过期 → 授予。
        """
        entry = self.entries.pop(request.key, None)
        if entry is not None and entry.alive:
            entry.expired_at = self.clock.now
            entry.reason = 'caller_deadline'
            self.pending_cancel.add(entry.request)
            self.cancelled_entries[entry.request] = entry

    # ---- 补给与仲裁 -------------------------------------------------

    def refill(self, tick):
        before = self.balance
        self.balance = min(self.spec['max_balance'], self.balance + self.spec['amount'])
        self.observations.event('quota_refill', pool=self.key, at=tick,
                                amount=self.spec['amount'], balance=self.balance)
        self.allocate(tick, before)

    def allocate(self, at, balance_before):
        ledger = Ledger(at=at, refill=self.spec['amount'], balance_before=balance_before,
                        balance_after=self.balance)
        # 先统一留痕本拍因调用方期限撤出的申请：它们不占额度。
        for key in sorted(self.pending_cancel):
            entry = self.cancelled_entries.pop(key, None)
            self.pending_cancel.discard(key)
            if entry is not None:
                ledger.expired.append((entry.request, entry.kind, entry.reason))
                self.observations.event('quota_expired', request=entry.request, kind=entry.kind,
                                        pool=self.key, reason=entry.reason,
                                        ready_at=entry.ready_at, expired_at=at)
                if self.on_expired is not None:
                    self.on_expired(entry)
        # 再处理等待到点（max_wait 或期限）的失效：失效申请不占额度。
        for entry in [e for e in self.entries.values() if e.alive and self._overdue(e, at)]:
            self._mark_expired(entry, at, ledger)
        ready = [e for e in self.entries.values() if e.alive]

        # 第一轮：逐类轮询，每类本拍至多授予一个，先覆盖等待最久的类。
        first_round, seen = [], set()
        for kind in self._rotated_classes():
            candidates = [e for e in ready if e.kind == kind]
            if not candidates or kind in seen:
                continue
            seen.add(kind)
            first_round.append(min(candidates, key=lambda e: (e.ready_at, e.serial)))
        granted_classes = set()
        for entry in first_round:
            if self.balance <= 0:
                continue
            self._grant(entry, at, 'fair_turn')
            ledger.granted.append((entry.request, entry.kind, 'fair_turn'))
            granted_classes.add(entry.kind)

        # 第二轮：仍有余额时按交接策略处理本拍剩余机会。
        if self.balance > 0:
            leftovers = [e for e in self.entries.values() if e.alive]
            if leftovers:
                self._allocate_leftovers(at, ledger, leftovers, granted_classes)

        deferred = {(entry.request, entry.kind) for entry in self.entries.values() if entry.alive}
        ledger.deferred = sorted(deferred)
        ledger.balance_after = self.balance
        self.ledger.append(ledger)

    def _allocate_leftovers(self, at, ledger, leftovers, granted_classes):
        """本拍剩余机会的交接仲裁。

        紧急申请 = 本拍不授予、等到下一拍就会失效的申请，分两类：
          wait_guarantee：再等一拍将超过「退避后最多再等」的普通类申请；
          alert_deadline：下一拍前到达调用方期限的告警申请。
        两条策略只在紧急申请争夺同一剩余席位时产生次序分歧，并逐笔留痕：
          公平口径先保普通类等待保证；告警优先口径先保临期告警。
        """
        next_tick = at + self.spec['period_ms']
        alert_first = self.spec['policy'] == ALERT_FIRST
        urgent, normal = [], []
        for entry in leftovers:
            will_expire = next_tick >= entry.expires_at()
            if not will_expire:
                normal.append(entry)
                continue
            reason = 'alert_deadline' if entry.kind in self.spec['alert_classes'] \
                else 'wait_guarantee'
            urgent.append((reason, entry))

        urgent_kinds = {entry.kind for _, entry in urgent}
        if len(urgent_kinds) > 1:
            ledger.conflicts.append(self._conflict_note(at, urgent, alert_first))

        def urgency_key(item):
            reason, entry = item
            # 策略决定两类紧急申请的先后；同类内按入闸门先后。
            if alert_first:
                tier = 0 if reason == 'alert_deadline' else 1
            else:
                tier = 0 if reason == 'wait_guarantee' else 1
            return tier, entry.ready_at, entry.serial

        ordered = [entry for _, entry in sorted(urgent, key=urgency_key)]
        ordered += sorted(normal, key=lambda e: (self._rank(e.kind), e.ready_at, e.serial))
        rule_of = {entry.request: reason for reason, entry in urgent}

        for entry in ordered:
            rule = rule_of.get(entry.request, 'fair_turn')
            if self.balance <= 0:
                # 剩余席位耗尽，仍有申请落空：明确记录被放弃的一方及口径。
                if rule in ('wait_guarantee', 'alert_deadline'):
                    ledger.conflicts.append(
                        f'{entry.request}（{entry.kind}）本拍未获剩余席位，将在 '
                        f'{entry.expires_at()} ms 失效；{self._policy_name()}口径下'
                        f'{self._rule_caption(rule)}让位于更高优先项')
                continue
            if rule in ('wait_guarantee', 'alert_deadline'):
                ledger.conflicts.append(
                    f'{entry.request}（{entry.kind}）本拍不授予将在 {entry.expires_at()} ms 失效，'
                    f'{self._policy_name()}口径{self._precedence(rule)}'
                    f'安排{self._rule_caption(rule)}')
            self._grant(entry, at, rule)
            ledger.granted.append((entry.request, entry.kind, rule))
            granted_classes.add(entry.kind)

    def _precedence(self, rule):
        alert_first = self.spec['policy'] == ALERT_FIRST
        alert_wins = rule == 'alert_deadline'
        return '优先' if alert_first == alert_wins else '在更高优先项之后'

    def _conflict_note(self, at, urgent, alert_first):
        listed = [(entry.request, entry.kind, reason) for reason, entry in urgent]
        return (f't={at} 剩余席位被临期申请同时争夺 {listed}，'
                f'口径={self._policy_name()}，'
                f"{'先保临期告警，普通类等待保证次之' if alert_first else '先保普通类等待保证，临期告警次之'}")

    def _policy_name(self):
        return '告警优先' if self.spec['policy'] == ALERT_FIRST else '公平轮询'

    @staticmethod
    def _rule_caption(rule):
        return {'wait_guarantee': '普通类等待保证',
                'alert_deadline': '临期告警剩余机会'}.get(rule, rule)

    # ---- 内部工具 ---------------------------------------------------

    def _grant(self, entry, at, rule):
        self.balance -= 1
        entry.granted_at = at
        self.entries.pop(entry.request, None)
        self.grants_by_class[entry.kind] += 1
        if self.class_order:
            self.cursor = (self._rank(entry.kind) + 1) % len(self.class_order)
        self.observations.event('quota_granted', request=entry.request, kind=entry.kind,
                                pool=self.key, rule=rule, balance=self.balance, ready_at=entry.ready_at)
        if self.on_grant is not None:
            self.on_grant(entry)

    def _mark_expired(self, entry, at, ledger):
        entry.expired_at = at
        entry.reason = self._expiry_reason(entry, at)
        self.entries.pop(entry.request, None)
        ledger.expired.append((entry.request, entry.kind, entry.reason))
        self.observations.event('quota_expired', request=entry.request, kind=entry.kind,
                                pool=self.key, reason=entry.reason,
                                ready_at=entry.ready_at, expired_at=at)
        if self.on_expired is not None:
            self.on_expired(entry)

    def _expiry_reason(self, entry, at):
        if at >= entry.deadline_at and entry.deadline_at <= entry.wait_expires_at:
            return 'caller_deadline'
        return 'max_wait'

    def _overdue(self, entry, at):
        return at >= entry.deadline_at or at >= entry.wait_expires_at

    def _rank(self, kind):
        return self.class_order.index(kind)

    def _rotated_classes(self):
        n = len(self.class_order)
        if n == 0:
            return []
        return [self.class_order[(self.cursor + i) % n] for i in range(n)]
