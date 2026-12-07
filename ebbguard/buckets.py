"""采样桶复核：从事故留下的按类窗口计数还原可行明细，逐条复演候选策略。

复核约定：采样桶是事故窗口的完整到达记录。桶为半开区间，可以相交；
窗内未列出的类计数为零，到达只落在桶覆盖的毫秒；可另设同毫秒到达总数上限。
同一到达被每个覆盖它的窗口各计一次。
"""
from bisect import bisect_left, bisect_right
from collections import Counter

from .capacity import normalize_pools
from .gates import assess
from .input_fields import Invalid, fields, integer, key, label, sequence, unique
from .policies import normalize_policy
from .runs import run_record
from .scenarios import normalize_scenario

COUNT_LIMIT = 100000  # 可行明细计数上限，超过则总数记为未知
NODE_LIMIT = 200000  # 明细枚举的搜索节点上限


class SearchOverflow(Exception):
    """明细枚举超出安全上限。"""


def public_class(row):
    return {k: row[k] for k in ('key', 'label', 'deadline', 'route')}


def normalize_classes(values, pools):
    out = []
    for row in sequence(values, '请求类', 1, 12):
        fields(row, 'key label deadline route work', '请求类')
        name = key(row['key'], '请求类编号')
        if len(name) > 36:
            raise Invalid('复核的请求类编号须不超过 36 位，以便生成明细编号')
        route = [key(pool, '路由池编号') for pool in sequence(row['route'], '阶段路由', 1, 4)]
        if not set(route) <= pools.keys():
            raise Invalid('阶段路由包含未知资源池')
        work = [integer(ms, '阶段耗时', 1, 10000)
                for ms in sequence(row['work'], '阶段耗时', len(route), len(route))]
        out.append({'key': name, 'label': label(row['label'], '请求类名称'),
                    'deadline': integer(row['deadline'], '调用方期限', 1, 10000),
                    'route': route, 'work': work})
    return unique(out, '请求类')


def normalize_buckets(values, classes, span):
    out = []
    for row in sequence(values, '采样桶', 1, 24):
        fields(row, 'start end counts', '采样桶')
        start = integer(row['start'], '桶起点', 0, span - 1)
        end = integer(row['end'], '桶终点', start + 1, span)
        counts = row['counts']
        if not isinstance(counts, dict) or not 1 <= len(counts) <= 12:
            raise Invalid('桶计数须为 1–12 个类的计数表')
        for name, n in counts.items():
            key(name, '请求类编号')
            if name not in classes:
                raise Invalid('采样桶引用了未知请求类')
            integer(n, '桶计数', 0, 400)
        out.append({'start': start, 'end': end, 'counts': dict(counts)})
    total = sum(n for row in out for n in row['counts'].values())
    if total == 0:
        raise Invalid('采样桶计数全为零，没有需要复演的请求')
    if total > 400:
        raise Invalid('采样桶计数合计须不超过 400')
    return out


def normalize_review(value):
    fields(value, 'label span pools classes buckets per_ms policy limits budget', '复核单')
    name = label(value['label'], '复核名称')
    span = integer(value['span'], '观测窗终点', 1, 120000)
    pools = normalize_pools(value['pools'], span)
    classes = normalize_classes(value['classes'], pools)
    buckets = normalize_buckets(value['buckets'], classes, span)
    covered = {at for row in buckets for at in range(row['start'], row['end'])}
    if len(covered) > 128:
        raise Invalid('采样桶覆盖的毫秒数须不超过 128')
    per_ms = value['per_ms']
    if per_ms is not None:
        per_ms = integer(per_ms, '同毫秒到达上限', 1, 16)
    budget = integer(value['budget'], '探索预算', 1, 4096)
    template = {'pools': list(pools.values()),
                'classes': [public_class(row) for row in classes.values()]}
    policy = normalize_policy(value['policy'], template)
    assess({'counts': {c: {} for c in classes}, 'pools': {}}, value['limits'])
    return {'label': name, 'span': span, 'pools': list(pools.values()),
            'classes': list(classes.values()), 'buckets': buckets, 'per_ms': per_ms,
            'policy': policy, 'limits': value['limits'], 'budget': budget}


class Placements:
    """计数约束的几何形状：覆盖毫秒、每窗每类需求与可落点。"""

    def __init__(self, spec):
        self.classes = sorted(row['key'] for row in spec['classes'])
        self.buckets = spec['buckets']
        self.per_ms = spec['per_ms']
        self.times = sorted({at for row in self.buckets
                             for at in range(row['start'], row['end'])})
        self.covering = {at: [i for i, row in enumerate(self.buckets)
                              if row['start'] <= at < row['end']] for at in self.times}
        self.need = {(i, c): row['counts'].get(c, 0)
                     for i, row in enumerate(self.buckets) for c in self.classes}
        self.total = sum(self.need.values())
        self.slots = {}
        for i, row in enumerate(self.buckets):
            for c in self.classes:
                self.slots[(i, c)] = [at for at in self.times
                                      if row['start'] <= at < row['end'] and self.allows(c, at)]

    def allows(self, c, at):
        return all(self.need[(i, c)] > 0 for i in self.covering[at])

    def choices(self, at, remaining):
        covering = self.covering[at]
        ups = [min(remaining[(i, c)] for i in covering) for c in self.classes]
        cap = self.per_ms if self.per_ms is not None else self.total
        current = [0] * len(self.classes)

        def rec(k, used):
            if k == len(self.classes):
                yield tuple(current)
                return
            for v in range(min(ups[k], cap - used) + 1):
                current[k] = v
                yield from rec(k + 1, used + v)
        yield from rec(0, 0)


def class_consistent(plan, c):
    """单类窗口计数是前缀和差分约束；一致当且仅当存在非负整数到达序列。"""
    times = plan.times
    edges = [(k + 1, k, 0) for k in range(len(times))]
    for i, row in enumerate(plan.buckets):
        lo = bisect_left(times, row['start'])
        hi = bisect_left(times, row['end'])
        n = plan.need[(i, c)]
        edges.append((lo, hi, n))
        edges.append((hi, lo, -n))
    dist = [0] * (len(times) + 1)
    for _ in range(len(times) + 1):
        changed = False
        for u, v, w in edges:
            if dist[v] > dist[u] + w:
                dist[v] = dist[u] + w
                changed = True
        if not changed:
            return True
    return False


def find_conflicts(plan):
    problems = []
    for i, row in enumerate(plan.buckets):
        length = row['end'] - row['start']
        if plan.per_ms is not None and sum(row['counts'].values()) > plan.per_ms * length:
            problems.append(f'窗 [{row["start"]},{row["end"]}) 的计数合计 {sum(row["counts"].values())} '
                            f'超过同毫秒上限 {plan.per_ms} × 窗长 {length}')
        for c in plan.classes:
            n = plan.need[(i, c)]
            if n and plan.per_ms is not None and n > plan.per_ms * length:
                problems.append(f'窗 [{row["start"]},{row["end"]}) 的 {c} 计数 {n} '
                                f'超过同毫秒上限 {plan.per_ms} × 窗长 {length}')
    if problems:
        return problems
    for c in plan.classes:
        if not class_consistent(plan, c):
            windows = '、'.join(f'[{row["start"]},{row["end"]}) 计 {row["counts"][c]}'
                                for row in plan.buckets if c in row['counts'])
            hint = '，未列出该类的窗口隐含零计数' if any(c not in row['counts'] for row in plan.buckets) else ''
            problems.append(f'{c} 类的窗计数互相矛盾（{windows}{hint}），无法同时成立')
    return problems


def interpret(plan):
    """按毫秒递增枚举全部可行明细，每条明细是 (到达时刻, 类) 序列。"""
    remaining = dict(plan.need)
    times = plan.times
    classes = plan.classes
    nodes = [0]

    def room_after(pos):
        at = times[pos]
        cap = plan.per_ms if plan.per_ms is not None else plan.total
        for i in range(len(plan.buckets)):
            for c in classes:
                left = remaining[(i, c)]
                if left <= 0:
                    continue
                slots = plan.slots[(i, c)]
                if left > (len(slots) - bisect_right(slots, at)) * cap:
                    return False
        return True

    def dfs(pos, out):
        nodes[0] += 1
        if nodes[0] > NODE_LIMIT:
            raise SearchOverflow
        if pos == len(times):
            yield out
            return
        at = times[pos]
        covering = plan.covering[at]
        for choice in plan.choices(at, remaining):
            for k, c in enumerate(classes):
                if choice[k]:
                    for i in covering:
                        remaining[(i, c)] -= choice[k]
            if room_after(pos):
                tail = [(at, c) for k, c in enumerate(classes) for _ in range(choice[k])]
                yield from dfs(pos + 1, out + tail)
            for k, c in enumerate(classes):
                if choice[k]:
                    for i in covering:
                        remaining[(i, c)] += choice[k]
    yield from dfs(0, [])


def build_scenario(spec, assignment):
    counters = Counter()
    works = {row['key']: row['work'] for row in spec['classes']}
    requests = []
    for at, c in assignment:
        counters[c] += 1
        requests.append({'key': f'{c}-{counters[c]}', 'class': c, 'at': at, 'work': works[c]})
    return normalize_scenario({
        'label': spec['label'], 'span': spec['span'], 'pools': spec['pools'],
        'classes': [public_class(row) for row in spec['classes']], 'requests': requests})


def run_review(spec):
    plan = Placements(spec)
    problems = find_conflicts(plan)
    witnesses = {'pass': None, 'fail': None, 'unknown': None}
    outcome = {'conflicts': problems, 'explored': 0, 'total': 0, 'exhausted': True,
               'budget': spec['budget'], 'witnesses': witnesses}
    if problems:
        outcome.update(verdict='conflict', summary='采样桶计数互相冲突，没有任何可行明细')
        return outcome
    explored = 0
    total = 0
    skipped = False
    try:
        for assignment in interpret(plan):
            total += 1
            if total > COUNT_LIMIT:
                raise SearchOverflow
            if explored < spec['budget'] and not (witnesses['pass'] and witnesses['fail']):
                scenario = build_scenario(spec, assignment)
                run = run_record(scenario, spec['policy'])
                gate = assess(run['result'], spec['limits'])
                explored += 1
                if witnesses[gate['status']] is None:
                    witnesses[gate['status']] = {'scenario': scenario, 'run': run, 'gate': gate}
            else:
                skipped = True
    except SearchOverflow:
        total = None
        skipped = True
    if total == 0:
        outcome.update(verdict='conflict',
                       conflicts=['各窗计数与同毫秒上限单独核对均合法，但放在一起无法同时安置'],
                       summary='采样桶计数互相冲突，没有任何可行明细')
        return outcome
    if total is None and explored == 0:
        outcome.update(verdict='unknown', exhausted=False,
                       summary='搜索上限内未找到可行明细，计数是否冲突未查清')
        return outcome
    exhausted = not skipped
    seen = {status for status, witness in witnesses.items() if witness is not None}
    if {'pass', 'fail'} <= seen:
        verdict = 'mixed'
    elif not exhausted or 'unknown' in seen:
        verdict = 'unknown'
    elif 'pass' in seen:
        verdict = 'pass'
    else:
        verdict = 'fail'
    if verdict == 'pass':
        summary = f'全部 {total} 条可行明细均通过门槛，候选策略可发'
    elif verdict == 'fail':
        summary = f'全部 {total} 条可行明细均未通过门槛，候选策略不可发'
    elif verdict == 'mixed':
        summary = f'可行明细同时存在通过与未通过（已复演 {explored} 条），候选策略不能确定可发'
    else:
        seen_text = ('已复演全部通过' if seen == {'pass'} else
                     '已复演全部未通过' if seen == {'fail'} else '部分明细证据不足')
        if total is None:
            summary = (f'探索预算 {spec["budget"]} 内复演 {explored} 条可行明细（{seen_text}），'
                       f'可行明细总数超出计数上限，剩余解释未查清')
        elif explored < total:
            summary = (f'探索预算 {spec["budget"]} 内复演 {explored} 条可行明细（{seen_text}），'
                       f'其余 {total - explored} 条可行明细未查清')
        else:
            summary = '部分可行明细的请求类没有样本，门槛证据不足，不能确定可发'
    outcome.update(verdict=verdict, summary=summary, explored=explored,
                   total=total, exhausted=exhausted)
    return outcome
