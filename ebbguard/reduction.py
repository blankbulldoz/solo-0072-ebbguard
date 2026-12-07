"""录制缩减：在不改变容量、时间与其余请求的前提下，删除可选原始请求，
为“旧策略下必须保留请求按期成功、候选策略下失败、事故窗内指定池的
候选超时后占槽比旧策略至少多出给定数”的配对差异寻找最小见证。

口径与搜索约定：

- 缩减只能从录制的 ``requests`` 中删除**可选**请求；``keep`` 是唯一必须
  保留的原始请求。资源池、降容窗、``span``、请求类以及幸存请求的
  ``at/work/class/key`` 全部原样保留，因此缩减录制仍是可收录、可两边
  重跑的规范录制。
- 一次**配对复演**指对同一个缩减录制分别复演旧策略（before）与候选
  策略（after），记一个配对预算单位；缓存命中不重复计数。
- 证据谓词是合取的三条：保留请求在旧策略下 ``ok`` 且终结不晚于调用方
  期限；它在候选策略下非 ``ok``；事故半开窗 ``[start,end)`` 内指定池的
  超时后占槽（每条 detached 占槽的“逻辑终结→物理释放”片段与窗的交集
  之和，单位槽位毫秒）差值 ``after-before >= min_delta``。
- 证据谓词对删除集合**不单调**：删掉一个请求可能取消一串重试，也可能
  放走下游长任务；单删 A、单删 B 都丢证据而联删 A+B 成立的情形真实
  存在。因此搜索依次做根校验、单删扫描、贪心递减、配对/成块联删、
  再贪心，并在预算内对当前见证做单删/全部真子集/全空间穷尽证明。
- 报告如实区分证明强度：``global``（全部 2^n 个删除集合已查，给出全局
  基数最小见证）、``inclusion``（见证的全部进一步删除子集均不成立）、
  ``single``（仅证明再删任意一个保留可选请求都不成立，即 1-极小）、
  ``best_effort``（预算截断，只有已查集合中的当前最小见证）。
"""

from itertools import combinations

from .identity import check_address, digest
from .input_fields import Invalid, integer, key
from .policies import normalize_policy
from .replay import replay

REDUCTION_KIND = 'ebb-recording-reduction-v1'

DEFAULT_BUDGET = 256
MAX_BUDGET = 100000
MAX_DELTA = 100_000_000
# 当前见证幸存可选请求数不超过该值时，枚举其全部进一步删除子集做包含极小证明。
PROOF_SUBSET_LIMIT = 10
# 可选请求数不超过该值且预算允许时，补齐全空间枚举以证明全局最小。
EXHAUSTIVE_N = 12
FRONTIER_LIMIT = 48

FAIL_RESULTS = ('attempt_timeout', 'deadline', 'queue_full')


# ---------------------------------------------------------------- 输入校验

def _pick(source, *names):
    for name in names:
        if name in source and source[name] is not None:
            return source[name]
    return None


def normalize_window(value):
    if not isinstance(value, dict) or set(value.keys()) != {'start', 'end'}:
        raise Invalid('事故窗须为 {"start": 整数, "end": 整数} 的半开区间')
    start = integer(value['start'], '事故窗起点', 0, 120000)
    end = integer(value['end'], '事故窗终点', 1, 120000)
    if start >= end:
        raise Invalid('事故窗采用左闭右开区间，起点须小于终点')
    return {'start': start, 'end': end}


def _normalize_window_param(value):
    window = _pick(value, 'window', 'incident_window')
    if isinstance(window, dict):
        return normalize_window(window)
    start = _pick(value, 'window_start', 'win_start', 'incident_start')
    end = _pick(value, 'window_end', 'win_end', 'incident_end')
    if start is not None and end is not None:
        return normalize_window({'start': start, 'end': end})
    return normalize_window(window)


def normalize_reduction_params(value):
    """校验缩减参数；``budget`` 缺省取默认配对预算。接受常见字段别名。"""
    if not isinstance(value, dict):
        raise Invalid('录制缩减参数须为 JSON 对象')
    keep = key(_pick(value, 'keep', 'keep_request', 'keep_key', 'target'),
               '必须保留的请求编号')
    pool = key(_pick(value, 'pool', 'pool_key', 'resource_pool'), '事故资源池编号')
    window = _normalize_window_param(value)
    min_delta = _pick(value, 'min_delta', 'min_pool_delta', 'required_delta',
                      'min_extra', 'min_delta_ms', 'required_extra')
    min_delta = integer(min_delta, '窗内池差值下限 min_delta', 0, MAX_DELTA)
    budget = _pick(value, 'budget', 'paired_budget', 'max_pairs', 'pair_budget',
                  'replay_budget', 'max_paired')
    if budget is None:
        budget = DEFAULT_BUDGET
    budget = integer(budget, '配对复演预算 budget', 1, MAX_BUDGET)
    return {'keep': keep, 'pool': pool, 'window': window,
            'min_delta': min_delta, 'budget': budget}


def parse_reduction_request(value):
    """解析公开 HTTP 请求：分离录制/策略的引用方式与缩减参数。

    支持内联 ``scenario``/``before``/``after``，或已落盘的
    ``scenario_id`` 与 ``before_run_id``/``after_run_id``；也接受
    ``before_id``/``after_id`` 别名，以及把 64 位摘要直接放在 ``scenario``。
    """
    if not isinstance(value, dict):
        raise Invalid('录制缩减请求须为 JSON 对象')
    params = normalize_reduction_params(value)
    scenario = value.get('scenario')
    scenario_id = value.get('scenario_id')
    if isinstance(scenario, str):
        if isinstance(scenario_id, str):
            raise Invalid('scenario 与 scenario_id 不能同时给出')
        check_address(scenario)
        scenario_id = scenario
        scenario = None
    before_run_id = value.get('before_run_id') or value.get('before_id')
    after_run_id = value.get('after_run_id') or value.get('after_id')
    descriptor = {
        'label': value.get('label'),
        'scenario': scenario,
        'scenario_id': scenario_id,
        'before': value.get('before'),
        'after': value.get('after'),
        'before_run_id': before_run_id,
        'after_run_id': after_run_id,
        'params': params,
    }
    if descriptor['scenario_id'] is not None:
        check_address(descriptor['scenario_id'])
    for name in ('before_run_id', 'after_run_id'):
        if descriptor[name] is not None:
            check_address(descriptor[name])
    has_inline_scenario = isinstance(descriptor['scenario'], dict)
    has_scenario_ref = isinstance(descriptor['scenario_id'], str)
    if not has_inline_scenario and not has_scenario_ref:
        raise Invalid('缩减请求须提供内联 scenario 或 scenario_id')
    inline_policy = isinstance(descriptor['before'], dict) and isinstance(descriptor['after'], dict)
    run_policy = (isinstance(descriptor['before_run_id'], str)
                  and isinstance(descriptor['after_run_id'], str))
    if inline_policy and run_policy:
        raise Invalid('内联 before/after 策略与 before_run_id/after_run_id 不能同时给出')
    if not inline_policy and not run_policy:
        if any(descriptor[name] is not None for name in
               ('before', 'after', 'before_run_id', 'after_run_id')):
            raise Invalid('两套策略必须以同一方式给出：要么同时给出内联 before 与 after，'
                          '要么同时给出 before_run_id 与 after_run_id')
        raise Invalid('缩减请求须提供两套策略：内联 before/after，或两个已落盘轮次编号')
    return descriptor


# ---------------------------------------------------------------- 证据口径

def window_after_timeout(result, pool_key, window):
    """计算事故窗内某池的“超时后占槽”槽位毫秒及逐条片段。

    每条 hold 是一次物理阶段占用 ``[start, end)``；``after_timeout_ms`` 是
    尝试逻辑终结（超时或期限）之后仍继续占槽的尾段长度，其起点可由
    ``end - after_timeout_ms`` 精确还原。窗内口径取该尾段与
    ``[window.start, window.end)`` 的整数交长。
    """
    start_w, end_w = window['start'], window['end']
    rows = []
    total = 0
    for hold in result['holds']:
        if hold['pool'] != pool_key or hold['after_timeout_ms'] <= 0:
            continue
        tail_start = hold['end'] - hold['after_timeout_ms']
        overlap = max(0, min(hold['end'], end_w) - max(tail_start, start_w))
        if overlap <= 0:
            continue
        rows.append({
            'request': hold['request'], 'class': hold['class'],
            'attempt': hold['attempt'], 'stage': hold['stage'],
            'hold_start': hold['start'], 'hold_end': hold['end'],
            'logical_end': tail_start, 'tail_ms': hold['after_timeout_ms'],
            'window_overlap_ms': overlap,
        })
        total += overlap
    return total, rows


def filter_scenario(scenario, deleted):
    """只删除请求行，其余录制事实原样保留。"""
    removed = set(deleted)
    reduced = dict(scenario)
    reduced['requests'] = [row for row in scenario['requests'] if row['key'] not in removed]
    return reduced


def _keep_summary(row):
    return {'key': row['key'], 'class': row['class'], 'at': row['at'],
            'deadline': row['deadline'], 'ended': row['ended'], 'result': row['result'],
            'on_time': row['result'] == 'ok' and row['ended'] is not None
            and row['ended'] <= row['deadline'],
            'attempts': [dict(attempt) for attempt in row['attempts']]}


def evaluate_deletion(scenario, before_policy, after_policy, params, deleted):
    """对一个删除集合执行配对复演并返回紧凑、可核对的判定证据。"""
    keep = params['keep']
    pool_key = params['pool']
    window = params['window']
    min_delta = params['min_delta']
    reduced = filter_scenario(scenario, deleted)
    before_result = replay(reduced, before_policy)
    after_result = replay(reduced, after_policy)
    before_keep = next(row for row in before_result['requests'] if row['key'] == keep)
    after_keep = next(row for row in after_result['requests'] if row['key'] == keep)
    before_metric, before_details = window_after_timeout(before_result, pool_key, window)
    after_metric, after_details = window_after_timeout(after_result, pool_key, window)
    delta = after_metric - before_metric
    before_on_time = before_keep['result'] == 'ok' and before_keep['ended'] is not None \
        and before_keep['ended'] <= before_keep['deadline']
    after_failed = after_keep['result'] in FAIL_RESULTS
    metric_holds = delta >= min_delta
    checks = {'keep_before_on_time': before_on_time,
              'keep_after_failed': after_failed,
              'pool_delta_meets': metric_holds}
    failed_checks = [name for name, ok in checks.items() if not ok]
    return {
        'deleted': list(deleted),
        'passed': not failed_checks,
        'checks': checks,
        'failed_checks': failed_checks,
        'metric_before_ms': before_metric,
        'metric_after_ms': after_metric,
        'delta_ms': delta,
        'min_delta_ms': min_delta,
        'keep_before': _keep_summary(before_keep),
        'keep_after': _keep_summary(after_keep),
        'pool_before_segments': before_details,
        'pool_after_segments': after_details,
    }


# ---------------------------------------------------------------- 预算化搜索

class BudgetStop(Exception):
    """配对预算耗尽；搜索在当前相位边界停止。"""


class DeletionSearch:
    """确定性的删除集合搜索；``evaluate(frozenset)->verdict`` 由调用方注入。"""

    def __init__(self, optional, budget, min_delta, evaluate):
        self.optional = list(optional)
        self.n = len(self.optional)
        self.budget = budget
        self.min_delta = min_delta
        self.evaluate = evaluate
        self.ledger = {}
        self.probe_order = []
        self.used = 0
        self.truncated = False
        self.best = None

    # -- 基础 ----------------------------------------------------------
    def canonical(self, deleted):
        present = frozenset(deleted)
        return tuple(key for key in self.optional if key in present)

    def _rank(self, deleted, verdict):
        return (len(deleted), verdict.get('delta_ms', 0) - self.min_delta,
                self.canonical(deleted))

    def probe(self, deleted):
        key = frozenset(deleted)
        cached = self.ledger.get(key)
        if cached is not None:
            return cached
        if self.used >= self.budget:
            raise BudgetStop()
        verdict = self.evaluate(key)
        self.used += 1
        self.ledger[key] = verdict
        self.probe_order.append(key)
        if verdict['passed']:
            if self.best is None or self._rank(key, verdict) > self._rank(self.best, self.ledger[self.best]):
                self.best = key
        return verdict

    def survivors(self, base):
        return [key for key in self.optional if key not in base]

    # -- 相位 ----------------------------------------------------------
    def phase_root(self):
        self.probe(frozenset())

    def phase_singletons(self):
        for key in self.optional:
            self.probe(frozenset({key}))

    def phase_greedy(self):
        """从当前最优见证出发，逐轮提交收益最大的单删，直到无单删可保证据。"""
        while True:
            base = self.best or frozenset()
            passing = []
            for key in self.survivors(base):
                verdict = self.probe(base | {key})
                if verdict['passed']:
                    passing.append((key, verdict))
            if not passing:
                return
            chosen, _ = max(passing, key=lambda item: (
                item[1]['delta_ms'] - self.min_delta,
                -self.optional.index(item[0])))
            self.best = base | {chosen}

    def phase_pairs(self, base):
        keys = self.survivors(base)
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                self.probe(base | {keys[i], keys[j]})

    def phase_joint(self):
        # 根上的全部对删：专门覆盖“单删皆失败、联删成立”的非单调陷阱。
        self.phase_pairs(frozenset())
        if self.best is not None and self.best != frozenset():
            self.phase_pairs(self.best)

    def phase_chunks(self):
        """ddmin 式成块删除：把当前幸存可选请求均分两半，各试删整块。"""
        base = self.best or frozenset()
        keys = self.survivors(base)
        if len(keys) < 3:
            return
        cut = max(1, len(keys) // 2)
        for chunk in (keys[:cut], keys[cut:]):
            self.probe(base | frozenset(chunk))

    def phase_prove_best(self):
        if self.best is None:
            return
        survivors = self.survivors(self.best)
        for key in survivors:  # 单删扩展（贪心通常已查，命中缓存）
            self.probe(self.best | {key})
        if len(survivors) <= PROOF_SUBSET_LIMIT:
            for size in range(2, len(survivors) + 1):
                for combo in combinations(survivors, size):
                    self.probe(self.best | frozenset(combo))

    def phase_exhaustive(self):
        """小空间且预算允许时补全全部删除集合，取得全局最小性证明。"""
        if self.n > EXHAUSTIVE_N:
            return
        for size in range(self.n + 1):
            for combo in combinations(self.optional, size):
                self.probe(frozenset(combo))

    def run(self):
        try:
            self.phase_root()
            self.phase_singletons()
            self.phase_greedy()
            self.phase_joint()
            self.phase_greedy()
            self.phase_chunks()
            self.phase_greedy()
            self.phase_prove_best()
            self.phase_exhaustive()
        except BudgetStop:
            self.truncated = True
        return self

    # -- 证明强度核算 --------------------------------------------------
    def minimality(self):
        space_size = 2 ** self.n
        global_checked = len(self.ledger) == space_size
        if self.best is None:
            return {'level': 'none', 'proven': False, 'global_space_size': space_size,
                    'checked_sets': len(self.ledger),
                    'claim': '预算内没有找到满足三条证据的删除集合。'}
        survivors = self.survivors(self.best)
        single_sets = [self.best | {key} for key in survivors]
        single_checked = all(key in self.ledger for key in single_sets)
        single_fail = single_checked and all(not self.ledger[key]['passed'] for key in single_sets)
        inclusion_sets = []
        for size in range(1, len(survivors) + 1):
            for combo in combinations(survivors, size):
                inclusion_sets.append(self.best | frozenset(combo))
        inclusion_checked = all(key in self.ledger for key in inclusion_sets)
        inclusion_fail = inclusion_checked and all(
            not self.ledger[key]['passed'] for key in inclusion_sets)
        if global_checked:
            level = 'global'
            claim = (f'已穷尽全部 {space_size} 种删除集合；见证删除 '
                     f'{len(self.best)} 个可选请求、保留 {1 + self.n - len(self.best)} 个请求，'
                     '是所有成立删法中保留请求最少的全局基数最小见证。')
        elif inclusion_fail:
            level = 'inclusion'
            claim = (f'已枚举当前见证的全部 {len(inclusion_sets)} 个进一步删除子集，均不满足证据；'
                     '该见证在删除方向上包含极小。但整个删除空间未穷尽，'
                     '鉴于谓词非单调，不能排除别处存在更小见证。')
        elif single_fail:
            level = 'single'
            claim = (f'已验证对当前见证再删任意一个保留可选请求（共 {len(survivors)} 个）都不成立，'
                     '即 1-极小；由于单删失败而联删可能成立，不能据此声称包含极小。')
        else:
            level = 'best_effort'
            claim = ('配对预算截断或证明相位未完成；当前见证是已查删除集合中最小的，'
                     '尚不提供任何极小性证明，可按续验范围加大预算继续。')
        return {'level': level, 'proven': level in ('global', 'inclusion', 'single'),
                'global_space_size': space_size, 'checked_sets': len(self.ledger),
                'global_checked': global_checked,
                'single_extensions_total': len(single_sets),
                'single_extensions_checked': sum(key in self.ledger for key in single_sets),
                'single_all_fail': single_fail if single_checked else None,
                'inclusion_subsets_total': len(inclusion_sets),
                'inclusion_subsets_checked': sum(key in self.ledger for key in inclusion_sets),
                'inclusion_all_fail': inclusion_fail if inclusion_checked else None,
                'claim': claim}


# ---------------------------------------------------------------- 续验范围

def build_continuation(search):
    """给出当前见证之后仍可继续验证的删除范围与确定性前沿。"""
    optional = search.optional
    best = search.best or frozenset()
    retained = [key for key in optional if key not in best]
    frontier = []
    total_moves = 0
    seen_canonical = set()

    def add(kind, deleted, hint):
        nonlocal total_moves
        key = frozenset(deleted)
        canonical = search.canonical(key)
        if key in search.ledger or canonical in seen_canonical:
            return
        seen_canonical.add(canonical)
        total_moves += 1
        if len(frontier) < FRONTIER_LIMIT:
            frontier.append({'kind': kind, 'deleted': list(canonical),
                             'delete_count': len(key), 'hint': hint})

    for key in retained:
        add('single', best | {key}, '在当前见证上再删这一个可选请求')
    for i in range(len(retained)):
        for j in range(i + 1, len(retained)):
            add('pair', best | {retained[i], retained[j]}, '在当前见证上联删两个保留可选请求')
    for i in range(len(optional)):
        for j in range(i + 1, len(optional)):
            add('pair_root', {optional[i], optional[j]}, '从全量录制直接联删这一对')
    surv = retained
    if len(surv) >= 3:
        cut = max(1, len(surv) // 2)
        add('chunk', best | frozenset(surv[:cut]), '成块删除前半幸存可选请求')
        add('chunk', best | frozenset(surv[cut:]), '成块删除后半幸存可选请求')
    if search.n <= EXHAUSTIVE_N:
        for size in range(1, search.n + 1):
            for combo in combinations(optional, size):
                add('subset', frozenset(combo), '全空间枚举中的一个删除集合')

    space_size = 2 ** search.n
    best_supersets = []
    for size in range(0, len(retained) + 1):
        for combo in combinations(retained, size):
            best_supersets.append(best | frozenset(combo))
    inclusion_missing = sum(key not in search.ledger for key in best_supersets)
    global_missing = space_size - len(search.ledger) if search.n <= EXHAUSTIVE_N else None
    return {
        'universe': optional,
        'universe_size': search.n,
        'keep_untouchable': True,
        'witness_deleted': list(search.canonical(best)) if search.best is not None else [],
        'witness_retained_optional': retained,
        'checked_sets': len(search.ledger),
        'space_size': space_size,
        'frontier': frontier,
        'frontier_shown': len(frontier),
        'frontier_total': total_moves,
        'budget_hint': {
            'to_finish_single': sum((best | {key}) not in search.ledger for key in retained),
            'to_finish_inclusion': inclusion_missing if len(retained) <= PROOF_SUBSET_LIMIT else None,
            'to_finish_global': global_missing,
            'note': '每个未查删除集合需要 1 个配对预算（旧/候选各一次复演）；已查集合有缓存。',
        },
        'can_continue': total_moves > 0,
    }


# ---------------------------------------------------------------- 报告装配

def run_reduction(scenario, before_value, after_value, params):
    """执行一次录制缩减，返回确定性的缩减报告（不含持久化编号）。"""
    job_label = params.get('label') if isinstance(params, dict) else None
    params = normalize_reduction_params(params)
    if job_label is not None:
        job_label = str(job_label)[:80] or None
    keep = params['keep']
    pool_key = params['pool']
    if keep not in {row['key'] for row in scenario['requests']}:
        raise Invalid(f'必须保留的请求 {keep} 不在录制中')
    if pool_key not in {row['key'] for row in scenario['pools']}:
        raise Invalid(f'事故资源池 {pool_key} 不在录制中')
    if params['window']['end'] > scenario['span']:
        raise Invalid('事故窗终点不得超过录制观测窗终点 span')
    before_policy = normalize_policy(before_value, scenario)
    after_policy = normalize_policy(after_value, scenario)
    optional = [row['key'] for row in scenario['requests'] if row['key'] != keep]

    def evaluate(deleted_set):
        deleted = [key for key in optional if key in deleted_set]
        return evaluate_deletion(scenario, before_policy, after_policy, params, deleted)

    search = DeletionSearch(optional, params['budget'], params['min_delta'], evaluate).run()
    minimality = search.minimality()
    continuation = build_continuation(search)
    root_verdict = search.ledger[frozenset()]

    witness = None
    if search.best is not None:
        deleted = list(search.canonical(search.best))
        verdict = search.ledger[search.best]
        reduced = filter_scenario(scenario, deleted)
        witness = {
            'deleted': deleted,
            'retained': [row['key'] for row in reduced['requests']],
            'deleted_count': len(deleted),
            'retained_count': len(reduced['requests']),
            'scenario': reduced,
            'verdict': verdict,
        }

    report = {
        'kind': REDUCTION_KIND,
        'label': job_label,
        'requirement': {
            'keep': keep, 'pool': pool_key, 'window': params['window'],
            'min_delta_ms': params['min_delta'],
            'predicate': ('保留请求旧策略按期成功且候选失败；事故窗内指定池候选'
                          '超时后占槽槽位毫秒减旧策略不小于 min_delta_ms'),
        },
        'recording': {'label': scenario['label'], 'span': scenario['span'],
                      'request_count': len(scenario['requests']),
                      'pool_keys': [row['key'] for row in scenario['pools']],
                      'class_keys': [row['key'] for row in scenario['classes']]},
        'policies': {'before': before_policy, 'after': after_policy},
        'root': {'deleted': [], 'passed': root_verdict['passed'],
                 'failed_checks': root_verdict['failed_checks'],
                 'metric_before_ms': root_verdict['metric_before_ms'],
                 'metric_after_ms': root_verdict['metric_after_ms'],
                 'delta_ms': root_verdict['delta_ms'],
                 'keep_before': root_verdict['keep_before'],
                 'keep_after': root_verdict['keep_after']},
        'witness': witness,
        'search': {
            'status': 'budget_truncated' if search.truncated else 'completed',
            'budget': {'requested': params['budget'], 'probe_limit': params['budget'],
                       'probes_used': search.used,
                       'paired_replays': search.used * 2,
                       'budget_remaining': max(0, params['budget'] - search.used)},
            'space_size': 2 ** search.n,
            'evaluated_sets': len(search.ledger),
            'evaluations': [search.ledger[key] for key in search.probe_order],
        },
        'minimality': minimality,
        'deletion_range': continuation,
    }
    report['digest'] = digest({key: value for key, value in report.items() if key != 'digest'})
    return report


# 语义别名，便于不同入口与调用方使用。
reduce_recording = run_reduction
reduce = run_reduction
