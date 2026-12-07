"""把两轮对照中的回退请求分配给可重叠的值守复盘片段。

片段以左闭右开时间窗、一个资源池和名额为边界。回退请求只要在原策略或
候选策略任一轮中于片段内排过该池的队、或占过该池的槽，就与片段有触点。
分配是多对一有容量上限的匹配：先尽量多覆盖回退请求，覆盖数相同时再让
置顶小组多接。片段之间的时间交叠在合并超时后占槽时只计一次。
"""
from .input_fields import Invalid, fields, flag, integer, key, label, sequence, unique


def normalize_segments(values, scenario):
    span = scenario['span']
    pools = {row['key'] for row in scenario['pools']}
    out = []
    for row in sequence(values, '复盘片段', 1, 16):
        fields(row, 'key label start end pool capacity pinned', '复盘片段')
        start = integer(row['start'], '片段起点', 0, span - 1)
        stop = integer(row['end'], '片段终点', start + 1, span)
        pool = key(row['pool'], '片段资源池')
        if pool not in pools:
            raise Invalid('复盘片段引用了未知资源池')
        out.append({'key': key(row['key'], '复盘片段编号'),
                    'label': label(row['label'], '复盘片段名称'),
                    'start': start, 'end': stop, 'pool': pool,
                    'capacity': integer(row['capacity'], '片段名额', 0, 400),
                    'pinned': flag(row['pinned'], '置顶标记')})
    return list(unique(out, '复盘片段').values())


class _Network:
    """小规模最小费用最大流；边容量为一，便于逐条读取分配结果。"""

    def __init__(self, size):
        self.size = size
        self.edges = [[] for _ in range(size)]

    def add(self, source, target, capacity, cost):
        forward = [target, capacity, cost, len(self.edges[target])]
        backward = [source, 0, -cost, len(self.edges[source])]
        self.edges[source].append(forward)
        self.edges[target].append(backward)
        return forward

    def _shortest(self, source, target):
        distances = [None] * self.size
        previous = [None] * self.size
        distances[source] = 0
        queue = [source]
        queued = [False] * self.size
        queued[source] = True
        while queue:
            node = queue.pop(0)
            queued[node] = False
            for index, edge in enumerate(self.edges[node]):
                if edge[1] <= 0:
                    continue
                distance = distances[node] + edge[2]
                if distances[edge[0]] is None or distance < distances[edge[0]]:
                    distances[edge[0]] = distance
                    previous[edge[0]] = (node, index)
                    if not queued[edge[0]]:
                        queued[edge[0]] = True
                        queue.append(edge[0])
        return previous if distances[target] is not None else None

    def run(self, source, target):
        while True:
            previous = self._shortest(source, target)
            if previous is None:
                return
            node = target
            while node != source:
                parent, index = previous[node]
                edge = self.edges[parent][index]
                edge[1] -= 1
                self.edges[node][edge[3]][1] += 1
                node = parent


def _match(requests, segments, eligible):
    request_nodes = {row['key']: index for index, row in enumerate(requests)}
    group_base = len(requests)
    source = group_base + len(segments)
    sink = source + 1
    network = _Network(sink + 1)
    for node in request_nodes.values():
        network.add(source, node, 1, 0)
    for index, segment in enumerate(segments):
        network.add(group_base + index, sink, segment['capacity'], 0)
    links = {}
    for row in requests:
        node = request_nodes[row['key']]
        for index, segment in enumerate(segments):
            if segment['key'] not in eligible[row['key']]:
                continue
            cost = -1 if segment['pinned'] else 0
            links[(row['key'], segment['key'])] = network.add(node, group_base + index, 1, cost)
    network.run(source, sink)
    chosen = {}
    for row in requests:
        for segment in segments:
            edge = links.get((row['key'], segment['key']))
            if edge is not None and edge[1] == 0:
                chosen[row['key']] = segment['key']
                break
    return chosen


def _overlap(left, right, start, stop):
    return max(0, min(right, stop) - max(left, start))


def _segment_cost(result, segment):
    total = 0
    for hold in result['holds']:
        if hold['pool'] == segment['pool'] and hold['after_timeout_ms'] > 0:
            start = hold['end'] - hold['after_timeout_ms']
            total += _overlap(start, hold['end'], segment['start'], segment['end'])
    return total


def _merged_windows(segments):
    by_pool = {}
    for segment in segments:
        by_pool.setdefault(segment['pool'], []).append((segment['start'], segment['end']))
    merged = {}
    for pool, windows in by_pool.items():
        rows = []
        for start, stop in sorted(windows):
            if rows and start <= rows[-1][1]:
                rows[-1][1] = max(rows[-1][1], stop)
            else:
                rows.append([start, stop])
        merged[pool] = rows
    return merged


def _covered_ms(start, stop, spans):
    return sum(min(stop, right) - max(start, left) for left, right in spans
               if max(start, left) < min(stop, right))


def _merged_cost(result, windows):
    """按池合并片段窗口，一段跨多个交叠片段的物理占槽在每个池内只计一次。"""
    total = 0
    for pool, spans in windows.items():
        for hold in result['holds']:
            if hold['pool'] != pool or hold['after_timeout_ms'] <= 0:
                continue
            total += _covered_ms(hold['end'] - hold['after_timeout_ms'], hold['end'], spans)
    return total


def _waiting_spans(result, request, pool):
    """一次尝试在某池从入队到开始、撤出或被拒的真实等待区间。"""
    spans = {}
    for event in result['events']:
        if event.get('request') != request or event.get('pool') != pool:
            continue
        identity = (event.get('attempt'), event.get('stage'))
        if event['event'] == 'queued':
            spans[identity] = {'at': event['at'], 'until': None,
                               'attempt': event.get('attempt'), 'stage': event.get('stage')}
        elif event['event'] in ('started', 'dequeued', 'rejected'):
            row = spans.get(identity)
            if row is not None and row['until'] is None:
                row['until'] = event['at']
    for row in spans.values():
        if row['until'] is None:
            row['until'] = result['end']
    return [span for _, span in sorted(spans.items(), key=lambda item: (item[1]['at'], item[0]))]


def _slot_spans(result, request, pool):
    return [{'start': hold['start'], 'end': hold['end'], 'after_timeout_ms': hold['after_timeout_ms'],
             'attempt': hold['attempt'], 'stage': hold['stage']}
            for hold in result['holds']
            if hold['request'] == request and hold['pool'] == pool]


def _queued_in(span, segment):
    if segment['start'] <= span['at'] < segment['end']:
        return True
    return span['at'] < segment['start'] < span['until']


def _contacts(before_result, after_result, request, segments):
    contacts = []
    eligible = []
    for segment in segments:
        touched = False
        for name, result in (('before', before_result), ('after', after_result)):
            waiting = [row for row in _waiting_spans(result, request, segment['pool'])
                       if _queued_in(row, segment)]
            slots = [row for row in _slot_spans(result, request, segment['pool'])
                     if row['start'] < segment['end'] and row['end'] > segment['start']]
            if waiting or slots:
                touched = True
                contacts.append({'segment': segment['key'], 'run': name, 'pool': segment['pool'],
                                 'queued': waiting, 'slots': slots})
        if touched:
            eligible.append(segment['key'])
    return eligible, contacts


def _touchpoints(before_result, after_result, request):
    pools = set()
    queue = []
    slots = []
    for name, result in (('before', before_result), ('after', after_result)):
        for event in result['events']:
            if event['event'] == 'queued' and event.get('request') == request:
                pools.add(event['pool'])
        for hold in result['holds']:
            if hold['request'] == request:
                pools.add(hold['pool'])
        for pool in sorted(pools):
            for span in _waiting_spans(result, request, pool):
                queue.append({'run': name, 'pool': pool, **span})
            for hold in _slot_spans(result, request, pool):
                slots.append({'run': name, 'pool': pool, **hold})
    return {'pools': sorted(pools), 'queue': queue, 'slots': slots}


def distribute(before_run, after_run, scenario, values):
    if before_run['scenario_id'] != after_run['scenario_id']:
        raise Invalid('值守分配需要同一份录制的两轮对照')
    before_result = before_run['result']
    after_result = after_run['result']
    segments = normalize_segments(values, scenario)
    before = {row['key']: row for row in before_result['requests']}
    after = {row['key']: row for row in after_result['requests']}
    regressions = [before[name] for name in sorted(before.keys() & after.keys())
                   if before[name]['result'] == 'ok' and after[name]['result'] != 'ok']

    eligible = {}
    contacts = {}
    for row in regressions:
        eligible[row['key']], contacts[row['key']] = _contacts(
            before_result, after_result, row['key'], segments)
    chosen = _match(regressions, segments, eligible)

    covered = {segment['key']: [] for segment in segments}
    requests = []
    for row in regressions:
        name = row['key']
        assignment = chosen.get(name)
        if assignment is None:
            reason = 'capacity_full' if eligible[name] else 'no_contact'
        else:
            reason = 'assigned'
            covered[assignment].append(name)
        out = {'key': name, 'class': row['class'],
               'before_result': row['result'], 'before_ended': row['ended'],
               'after_result': after[name]['result'], 'after_ended': after[name]['ended'],
               'segment': assignment, 'reason': reason,
               'eligible_segments': eligible[name], 'contacts': contacts[name]}
        if assignment is None:
            out['touchpoints'] = _touchpoints(before_result, after_result, name)
        requests.append(out)

    windows = _merged_windows(segments)
    segment_rows = []
    for segment in segments:
        old = _segment_cost(before_result, segment)
        new = _segment_cost(after_result, segment)
        segment_rows.append({**segment, 'after_timeout_ms': old + new,
                             'after_timeout_ms_by_run': {'before': old, 'after': new},
                             'covered': covered[segment['key']],
                             'assigned': len(covered[segment['key']]),
                             'remaining': segment['capacity'] - len(covered[segment['key']]),
                             'eligible': sum(1 for row in regressions
                                             if segment['key'] in eligible[row['key']])})

    old_cost = _merged_cost(before_result, windows)
    new_cost = _merged_cost(after_result, windows)
    assigned = sum(1 for row in requests if row['segment'] is not None)
    pinned = sum(1 for row in requests if row['segment'] is not None
                 and next(segment['pinned'] for segment in segments if segment['key'] == row['segment']))
    no_contact = sum(1 for row in requests if row['reason'] == 'no_contact')
    capacity_full = sum(1 for row in requests if row['reason'] == 'capacity_full')
    return {
        'scenario_id': before_run['scenario_id'],
        'segments': segment_rows,
        'requests': requests,
        'merged': {
            'after_timeout_ms': old_cost + new_cost,
            'after_timeout_ms_by_run': {'before': old_cost, 'after': new_cost},
            'window_ms_by_pool': {pool: sum(stop - start for start, stop in spans)
                                  for pool, spans in windows.items()},
            'covered_requests': assigned,
        },
        'summary': {'regressions': len(regressions), 'assigned': assigned,
                    'no_contact': no_contact, 'capacity_full': capacity_full,
                    'pinned_assigned': pinned},
    }
