class Observations:
    def __init__(self, clock):
        self.clock = clock
        self.events = []
        self.holds = []
        self.samples = {}
        self.reservation_stats = {}

    def event(self, action, *, request=None, attempt=None, pool=None, **facts):
        row = {'seq': len(self.events) + 1, 'at': self.clock.now, 'event': action, **facts}
        if attempt is not None:
            row.update(request=attempt.request.key, attempt=attempt.number, stage=attempt.stage + 1)
        elif request is not None:
            row['request'] = request.key
        if pool is not None:
            row['pool'] = pool
        self.events.append(row)

    def sample(self, pool):
        row = {'at': self.clock.now, 'slots': pool.slots, 'busy': pool.busy,
               'waiting': len(pool.waiting)}
        protected = getattr(pool, 'protection', None)
        if protected is not None:
            reserved = min(protected['reserve'], pool.slots)
            row.update(protected_waiting=len(pool.p_wait),
                      normal_waiting=len(pool.n_wait),
                      reserved=reserved,
                      borrowed=sum(1 for seat in pool.running.values()
                                   if seat['lane'] == 'reserve-borrow'))
            watched = ('slots', 'busy', 'waiting', 'protected_waiting',
                       'normal_waiting', 'reserved', 'borrowed')
        else:
            watched = ('slots', 'busy', 'waiting')
        history = self.samples.setdefault(pool.key, [])
        if not history or any(row[k] != history[-1][k] for k in watched):
            history.append(row)

    def hold(self, pool, attempt, start):
        stop = self.clock.now
        ended = attempt.ended if attempt.ended is not None else stop
        self.holds.append({'pool': pool, 'request': attempt.request.key, 'class': attempt.request.spec['class'],
                           'attempt': attempt.number, 'stage': attempt.stage + 1, 'start': start,
                           'end': stop, 'after_timeout_ms': stop - max(start, min(ended, stop))})
