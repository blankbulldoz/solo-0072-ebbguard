class Observations:
    def __init__(self, clock):
        self.clock = clock
        self.events = []
        self.holds = []
        self.samples = {}

    def event(self, action, *, request=None, attempt=None, pool=None, **facts):
        row = {'seq': len(self.events) + 1, 'at': self.clock.now, 'event': action, **facts}
        if attempt is not None:
            row.update(request=attempt.request.key, occ=attempt.request.occ,
                       attempt=attempt.number, stage=attempt.stage + 1)
        elif request is not None:
            row['request'] = request.key
            row['occ'] = request.occ
        if pool is not None:
            row['pool'] = pool
        self.events.append(row)

    def sample(self, pool):
        row = {'at': self.clock.now, 'slots': pool.slots, 'busy': pool.busy,
               'waiting': len(pool.waiting)}
        history = self.samples.setdefault(pool.key, [])
        if not history or any(row[k] != history[-1][k] for k in ('slots', 'busy', 'waiting')):
            history.append(row)

    def hold(self, pool, attempt, start):
        stop = self.clock.now
        ended = attempt.ended if attempt.ended is not None else stop
        self.holds.append({'pool': pool, 'request': attempt.request.key, 'occ': attempt.request.occ,
                           'class': attempt.request.spec['class'],
                           'attempt': attempt.number, 'stage': attempt.stage + 1, 'start': start,
                           'end': stop, 'after_timeout_ms': stop - max(start, min(ended, stop))})
