from dataclasses import dataclass, field

from .clock import Phase


@dataclass
class WriteEntry:
    op_class: str
    key: str
    op_id: int
    pool: str
    leader: object
    retain_ms: int
    state: str = 'running'
    started_at: int | None = None
    commit_at: int | None = None
    expires_at: int | None = None
    result: str | None = None
    waiters: list = field(default_factory=list)
    shared: list = field(default_factory=list)
    reused: list = field(default_factory=list)

    @property
    def identity(self):
        return self.op_class, self.key


class WriteRegistry:
    """按请求类隔离的同键写操作登记处。

    任一时刻每个 (请求类, 键) 至多有一个写入：后到者要么等待共享结果，
    要么按策略取得可重试的 write_busy。提交只在副作用阶段实际完成时发生，
    提交结果保留 retain_ms 毫秒，保留期内复用不再占用写池。
    """

    def __init__(self, clock, observations, controller, classes, retries):
        self.clock = clock
        self.observations = observations
        self.controller = controller
        self.classes = classes
        self.retries = retries
        self.entries = {}
        self.serial = {}
        self.history = []

    def _new_entry(self, attempt):
        identity = (attempt.request.kind['key'], attempt.request.key)
        self.serial[identity] = self.serial.get(identity, 0) + 1
        policy = self.retries[identity[0]]
        entry = WriteEntry(identity[0], identity[1], self.serial[identity], attempt.pool,
                           attempt, policy['retain_ms'])
        self.entries[identity] = entry
        return entry

    def _expire(self, entry):
        self.observations.event('write_expired', request=entry.leader.request, pool=entry.pool,
                                op_class=entry.op_class, op=entry.key, op_id=entry.op_id,
                                expires_at=entry.expires_at)
        self.entries.pop(entry.identity, None)
        entry.state = 'expired'
        self.history.append(entry)

    def intercept(self, attempt):
        """返回 None（正常入池）、wait、busy 或 reuse。"""
        if not attempt.commit_stage:
            return None
        request = attempt.request
        identity = (request.kind['key'], request.key)
        entry = self.entries.get(identity)
        now = self.clock.now
        if entry is not None and entry.state == 'committed' and now >= entry.expires_at:
            self._expire(entry)
            entry = None
        if entry is None:
            self._new_entry(attempt)
            return None
        if entry.state == 'running':
            if self.retries[identity[0]]['duplicate'] == 'backoff':
                self.observations.event('write_busy', attempt=attempt, pool=entry.pool,
                                        op_class=entry.op_class, op=entry.key, op_id=entry.op_id)
                return 'busy'
            entry.waiters.append(attempt)
            self.observations.event('write_shared', attempt=attempt, pool=entry.pool,
                                    op_class=entry.op_class, op=entry.key, op_id=entry.op_id,
                                    leader_occ=entry.leader.request.occ)
            return 'wait'
        entry.reused.append({'occ': request.occ, 'at': now, 'mode': 'retained'})
        self.observations.event('write_reused', attempt=attempt, pool=entry.pool,
                                op_class=entry.op_class, op=entry.key, op_id=entry.op_id,
                                commit_at=entry.commit_at)
        return 'reuse'

    def stage_started(self, attempt):
        if not attempt.commit_stage:
            return
        entry = self.entries.get((attempt.request.kind['key'], attempt.request.key))
        if entry is not None and entry.leader.identity == attempt.identity and entry.started_at is None:
            entry.started_at = self.clock.now
            self.observations.event('write_started', attempt=attempt, pool=entry.pool,
                                    op_class=entry.op_class, op=entry.key, op_id=entry.op_id)

    def attempt_ended(self, attempt):
        if not attempt.commit_stage:
            return
        identity = (attempt.request.kind['key'], attempt.request.key)
        entry = self.entries.get(identity)
        if entry is None:
            return
        entry.waiters = [w for w in entry.waiters if w.identity != attempt.identity]
        if entry.leader.identity != attempt.identity or entry.state != 'running' \
                or entry.started_at is not None:
            return
        # 副作用尚未开始就失去发起尝试：操作作废，等待者按可重试忙碌处理。
        self.observations.event('write_aborted', attempt=attempt, pool=entry.pool,
                                op_class=entry.op_class, op=entry.key, op_id=entry.op_id)
        self.entries.pop(identity, None)
        entry.state = 'aborted'
        self.history.append(entry)
        for waiter in entry.waiters:
            if waiter.result == 'open':
                self.controller.failure(waiter, 'write_busy')

    def stage_finished(self, attempt):
        if not attempt.commit_stage:
            return
        identity = (attempt.request.kind['key'], attempt.request.key)
        entry = self.entries.get(identity)
        if entry is None or entry.leader.identity != attempt.identity or entry.state != 'running':
            return
        entry.state = 'committed'
        entry.result = 'ok'
        entry.commit_at = self.clock.now
        entry.expires_at = entry.commit_at + entry.retain_ms
        self.clock.schedule(entry.expires_at, Phase.EXPIRY, (entry.op_class, entry.key, entry.op_id),
                            self._expire, entry)
        self.observations.event('write_committed', attempt=attempt, pool=entry.pool,
                                op_class=entry.op_class, op=entry.key, op_id=entry.op_id,
                                commit_at=entry.commit_at, expires_at=entry.expires_at,
                                detached=attempt.result != 'open')
        if attempt.result == 'open':
            # 发起尝试仍存活：提交即其成功终局。
            self.controller.share_commit(attempt, entry)
        waiters = sorted(entry.waiters, key=lambda w: w.identity)
        entry.waiters = []
        for waiter in waiters:
            if waiter.result != 'open':
                continue
            entry.shared.append(waiter.request.occ)
            entry.reused.append({'occ': waiter.request.occ, 'at': entry.commit_at, 'mode': 'shared'})
            self.observations.event('write_reused', attempt=waiter, pool=entry.pool,
                                    op_class=entry.op_class, op=entry.key, op_id=entry.op_id,
                                    commit_at=entry.commit_at)
            self.controller.share_commit(waiter, entry)

    def ledger(self):
        rows = []
        for entry in [*self.history, *self.entries.values()]:
            rows.append({'class': entry.op_class, 'key': entry.key, 'op_id': entry.op_id,
                         'pool': entry.pool, 'leader_occ': entry.leader.request.occ,
                         'leader_attempt': entry.leader.number, 'started_at': entry.started_at,
                         'committed_at': entry.commit_at, 'result': entry.result,
                         'retain_ms': entry.retain_ms, 'expires_at': entry.expires_at,
                         'waiter_occ': list(entry.shared),
                         'reused': list(entry.reused), 'side_effect': 1 if entry.commit_at is not None else 0})
        return sorted(rows, key=lambda row: (row['class'], row['key'], row['op_id']))
