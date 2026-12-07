"""独立规则模型。

只依据 PROJECT_SPEC.md 与 README.md 的公开文字重写同拍事件次序、请求与尝试
生命周期、池槽分派和占槽记账。刻意不导入 ebbguard 的任何模块，也不复用其
调度、生命周期或池实现，避免把产品实现的同一种解释当成预期。

``faults`` 仅供检查自证：把已知错误规则注入本模型，确认断言确实能区分它们。
产品复演不参与故障注入。
"""
import heapq
from itertools import count

# 同一毫秒内的既定次序：先交割完成的工作，再处理请求期限与单次尝试期限，
# 然后更新容量，最后接收新尝试。池在整拍动作结束后统一分派。
COMPLETE, DEADLINE, TIMEOUT, SUPPLY, ARRIVAL = range(5)

# 检查用故障表；正常模型不带任何故障。
KNOWN_FAULTS = {
    'deadline_first',        # 请求期限抢在完成之前
    'attempt_timeout_first', # 单次尝试期限抢在完成之前
    'release_on_timeout',    # 尝试结束即释放仍由后台阶段占用的槽
    'keep_stale',            # 到期的等待尝试不从队列撤下，之后仍被分派
    'dispatch_before_capacity',  # 完成交割后立即分派，早于同拍容量更新
    'retry_at_deadline',     # 退避恰好落在逻辑期限时仍安排新尝试
}


def split_capacity(pool_spec, at):
    """降容窗左闭右开；窗外为常态槽位。"""
    for window in pool_spec['windows']:
        if at < window['start']:
            break
        if at < window['end']:
            return window['slots']
    return pool_spec['slots']


class Model:
    def __init__(self, scenario, policy, faults=()):
        unknown = set(faults) - KNOWN_FAULTS
        if unknown:
            raise ValueError(f'未知故障注入：{sorted(unknown)}')
        self.faults = set(faults)
        self.scenario = scenario
        self.policy = policy
        self.now = 0
        self.queue = []
        self.serial = count()
        self.events = []
        self.holds = []
        self.samples = {}
        self.retry_rules = {row['key']: row for row in policy['retries']}
        self.class_rules = {row['key']: row for row in scenario['classes']}
        self.limits = {row['key']: row['waiting'] for row in policy['queues']}
        self.pools = {
            spec['key']: {'spec': spec, 'waiting': [], 'busy': 0, 'slots': spec['slots']}
            for spec in scenario['pools']}
        self.requests = {
            spec['key']: {'key': spec['key'], 'spec': spec,
                          'kind': self.class_rules[spec['class']],
                          'rule': self.retry_rules[spec['class']],
                          'attempts': [], 'result': 'open', 'ended': None}
            for spec in scenario['requests']}

    # ---- 时钟与记录 ---------------------------------------------------
    def at(self, moment, phase, order, fn, *args):
        heapq.heappush(self.queue, (moment, phase, order, next(self.serial), fn, args))

    def note(self, action, *, request=None, attempt=None, pool=None, **facts):
        row = {'at': self.now, 'event': action, **facts}
        if attempt is not None:
            row.update(request=attempt['request']['key'], attempt=attempt['number'],
                       stage=attempt['stage'] + 1)
        elif request is not None:
            row['request'] = request['key']
        if pool is not None:
            row['pool'] = pool
        self.events.append(row)

    def record_sample(self, pool):
        name = pool['spec']['key']
        row = {'at': self.now, 'slots': pool['slots'], 'busy': pool['busy'],
               'waiting': len(pool['waiting'])}
        history = self.samples.setdefault(name, [])
        if not history or any(row[k] != history[-1][k]
                              for k in ('slots', 'busy', 'waiting')):
            history.append(row)

    # ---- 主循环 -------------------------------------------------------
    def run(self):
        for spec in self.scenario['pools']:
            cuts = {0}
            for window in spec['windows']:
                cuts.update((window['start'], window['end']))
            for cut in sorted(cuts):
                self.at(cut, SUPPLY, (spec['key'],), self.capacity, spec['key'])
        for spec in self.scenario['requests']:
            self.at(spec['at'], ARRIVAL, (spec['key'], 1),
                    self.arrive, self.requests[spec['key']])
        while self.queue:
            self.now = self.queue[0][0]
            while self.queue and self.queue[0][0] == self.now:
                _, _, _, _, fn, args = heapq.heappop(self.queue)
                fn(*args)
            # 所有同拍动作结束后才分派；时辰限停派不会在拍中挤进新槽。
            for pool in self.pools.values():
                self.dispatch(pool)

    def capacity(self, name):
        pool = self.pools[name]
        # 容量按事件生效；正常模型在分派前已应用同拍的全部容量事件。
        pool['slots'] = split_capacity(pool['spec'], self.now)
        self.note('capacity', pool=name, slots=pool['slots'], busy=pool['busy'])

    # ---- 请求与尝试 ---------------------------------------------------
    def arrive(self, request):
        self.note('arrival', request=request)
        self.at(request['spec']['at'] + request['kind']['deadline'], DEADLINE,
                (request['key'],), self.deadline, request)
        self.begin(request)

    def begin(self, request):
        if request['result'] != 'open':
            return
        attempt = {'request': request, 'number': len(request['attempts']) + 1,
                   'started': self.now, 'stage': 0, 'result': 'open',
                   'ended': None, 'waiting_in': None, 'running': None,
                   'slot_start': None, 'settled_early': False}
        request['attempts'].append(attempt)
        self.note('attempt', attempt=attempt)
        timeout_at = self.now + request['rule']['timeout']
        deadline_at = request['spec']['at'] + request['kind']['deadline']
        if timeout_at < deadline_at:
            self.at(timeout_at, TIMEOUT, (request['key'], attempt['number']),
                    self.failure, attempt, 'attempt_timeout')
        self.enqueue(attempt)

    def pool_for(self, attempt):
        return self.pools[attempt['request']['kind']['route'][attempt['stage']]]

    def enqueue(self, attempt):
        pool = self.pool_for(attempt)
        pool['waiting'].append(attempt)
        attempt['waiting_in'] = pool['spec']['key']
        self.note('queued', attempt=attempt, pool=pool['spec']['key'])

    def cancel(self, attempt):
        pool = self.pools[attempt['waiting_in']]
        pool['waiting'].remove(attempt)
        attempt['waiting_in'] = None
        self.note('dequeued', attempt=attempt, pool=pool['spec']['key'])

    def close_attempt(self, attempt, result):
        attempt['result'] = result
        attempt['ended'] = self.now
        if attempt['waiting_in'] is not None:
            if 'keep_stale' in self.faults:
                # 故障：到期尝试留在队列里，并把等待标记保留下来，之后会被分派。
                attempt['stale'] = True
            else:
                self.cancel(attempt)
        if 'release_on_timeout' in self.faults and attempt['running'] is not None:
            pool = self.pools[attempt['running']]
            pool['busy'] -= 1
            ended = attempt['ended']
            self.holds.append({
                'pool': pool['spec']['key'], 'request': attempt['request']['key'],
                'class': attempt['request']['spec']['class'], 'attempt': attempt['number'],
                'stage': attempt['stage'] + 1, 'start': attempt['slot_start'], 'end': ended,
                'after_timeout_ms': 0})
            attempt['settled_early'] = True
            attempt['released_pool'] = attempt['running']
            attempt['running'] = None
        self.note('attempt_ended', attempt=attempt, result=result)

    def close_request(self, request, result):
        request['result'] = result
        request['ended'] = self.now
        self.note('request_ended', request=request, result=result)

    def failure(self, attempt, reason):
        if attempt['result'] != 'open':
            return
        request = attempt['request']
        self.close_attempt(attempt, reason)
        due = self.now + request['rule']['backoff']
        deadline_at = request['spec']['at'] + request['kind']['deadline']
        allowed = attempt['number'] < request['rule']['limit']
        allowed = allowed and (due <= deadline_at if 'retry_at_deadline' in self.faults
                               else due < deadline_at)
        if allowed:
            self.note('retry_scheduled', attempt=attempt, due=due)
            self.at(due, ARRIVAL, (request['key'], attempt['number'] + 1),
                    self.begin, request)
        else:
            self.close_request(request, reason)

    def deadline(self, request):
        if request['result'] != 'open':
            return
        for attempt in request['attempts']:
            if attempt['result'] == 'open':
                self.close_attempt(attempt, 'deadline')
        self.close_request(request, 'deadline')

    # ---- 池与槽 -------------------------------------------------------
    def dispatch(self, pool):
        name = pool['spec']['key']
        while pool['waiting'] and pool['busy'] < pool['slots']:
            attempt = pool['waiting'].pop(0)
            attempt['waiting_in'] = None
            start = self.now
            finish = start + attempt['request']['spec']['work'][attempt['stage']]
            pool['busy'] += 1
            attempt['slot_start'] = start
            attempt['running'] = name
            self.note('started', attempt=attempt, pool=name, finish=finish)
            phase = COMPLETE
            if 'attempt_timeout_first' in self.faults:
                phase = TIMEOUT
            elif 'deadline_first' in self.faults:
                phase = DEADLINE
            self.at(finish, phase, (attempt['request']['key'], attempt['number']),
                    self.complete, attempt, start)
        excess = pool['waiting'][self.limits[name]:]
        for attempt in excess:
            pool['waiting'].remove(attempt)
            attempt['waiting_in'] = None
            self.note('rejected', attempt=attempt, pool=name)
            self.failure(attempt, 'queue_full')
        self.record_sample(pool)

    def complete(self, attempt, start):
        pool = self.pools[attempt['running'] or attempt.get('released_pool')]
        attempt['running'] = None
        if attempt['settled_early']:
            # 故障模型已提前释放该槽；完成只交割事件，不再重复扣减。
            pass
        else:
            pool['busy'] -= 1
            request = attempt['request']
            ended = attempt['ended'] if attempt['ended'] is not None else self.now
            self.holds.append({
                'pool': pool['spec']['key'], 'request': request['key'],
                'class': request['spec']['class'], 'attempt': attempt['number'],
                'stage': attempt['stage'] + 1, 'start': start, 'end': self.now,
                'after_timeout_ms': self.now - max(start, min(ended, self.now))})
        self.note('completed_stage', attempt=attempt, pool=pool['spec']['key'],
                  detached=attempt['result'] != 'open')
        if attempt['result'] != 'open':
            return
        route = attempt['request']['kind']['route']
        if attempt['stage'] + 1 == len(route):
            self.close_attempt(attempt, 'ok')
            self.close_request(attempt['request'], 'ok')
        else:
            attempt['stage'] += 1
            self.enqueue(attempt)
        if 'dispatch_before_capacity' in self.faults:
            # 故障：完成交割后立刻用尚未更新的容量分派。
            self.dispatch(pool)

    # ---- 输出 ---------------------------------------------------------
    def result(self):
        requests = [
            {'key': request['key'], 'class': request['spec']['class'],
             'at': request['spec']['at'],
             'deadline': request['spec']['at'] + request['kind']['deadline'],
             'ended': request['ended'], 'result': request['result'],
             'attempts': [{'number': a['number'], 'start': a['started'],
                           'end': a['ended'], 'result': a['result']}
                          for a in request['attempts']]}
            for request in self.requests.values()]
        pools = {name: {'busy_ms': 0, 'after_timeout_ms': 0} for name in self.pools}
        for hold in self.holds:
            pools[hold['pool']]['busy_ms'] += hold['end'] - hold['start']
            pools[hold['pool']]['after_timeout_ms'] += hold['after_timeout_ms']
        return {'requests': requests, 'events': self.events, 'holds': self.holds,
                'samples': self.samples, 'pools': pools,
                'end': max(self.scenario['span'], self.events[-1]['at'])}
