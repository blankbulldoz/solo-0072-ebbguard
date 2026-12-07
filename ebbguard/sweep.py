"""入口放量档位试算的编排、预算与判定报告。

试算网格是 ``所选录制 × 整数档位区间``。每个（录制，档位）恰好执行一次完整
复演并计数；值班员给出 ``max_replays`` 预算时，按“档位自低到高、同档按录制
选择顺序”的确定次序执行到预算为止。报告区分：

- ``safe``：该档在**每一份**所选录制上都通过逐类及时率与超时后占槽门槛；
- ``falsified``：任一已复演录制给出硬性反例（及时率未过或占槽超限），
  一个反例即可证伪该档，不假设档位单调；
- ``missing_evidence``：全部录制已复演，但存在零样本类（缺证，不得推荐）；
- ``unconfirmed``：预算截断，尚有录制×档位未复演。

合格档位可以不连续（挡得少→下游重试多→及时成功收敛），因此报告保留完整的
档位状态集合，推荐只取其中最高的 ``safe`` 档。
"""

from .gates import assess, parse_limits
from .identity import check_address, digest
from .input_fields import Invalid, fields, integer, sequence
from .policies import normalize_policy
from .tiering import plan_summary, tier_replay

TRIAL_FIELDS = 'scenario_ids window_ms tier_min tier_max policy limits max_replays'
MAX_RECORDINGS = 8
MAX_TIER = 400
MAX_BUDGET = 10000


def normalize_trial(value):
    """校验试算请求的结构与整数边界；策略与门槛按录制在执行前再校验。"""
    fields(value, TRIAL_FIELDS, '档位试算')
    raw_ids = sequence(value['scenario_ids'], '试算录制', 1, MAX_RECORDINGS)
    scenario_ids = []
    for sid in raw_ids:
        check_address(sid)
        if sid not in scenario_ids:
            scenario_ids.append(sid)
    window_ms = integer(value['window_ms'], '固定窗长', 1, 120000)
    tier_min = integer(value['tier_min'], '最低档位', 0, MAX_TIER)
    tier_max = integer(value['tier_max'], '最高档位', tier_min, MAX_TIER)
    budget = value['max_replays']
    if budget is not None:
        budget = integer(budget, '复演预算', 1, MAX_BUDGET)
    parse_limits(value['limits'])
    if not isinstance(value['policy'], dict):
        raise Invalid('试算策略须为策略对象')
    return {'scenario_ids': scenario_ids, 'window_ms': window_ms,
            'tier_min': tier_min, 'tier_max': tier_max,
            'policy': value['policy'], 'limits': value['limits'],
            'max_replays': budget}


def _counterexamples(pair):
    """从一次（录制，档位）结果中提取可核对的反例与缺证类。"""
    gate = pair['gate']
    counterexamples = []
    gaps = []
    if gate['status'] == 'fail':
        for row in gate['classes']:
            if row['status'] != 'fail':
                continue
            actual_floor = row['ok'] * 10000 // row['total'] if row['total'] else 0
            counterexamples.append({
                'kind': 'timely', 'class': row['key'],
                'ok': row['ok'], 'total': row['total'],
                'min_bps': row['min_bps'], 'actual_bps_floor': actual_floor,
                'actual_rate': round(row['ok'] / row['total'], 6) if row['total'] else 0,
                'message': (f"请求类 {row['key']} 及时率 {row['ok']}/{row['total']}"
                            f"（不低于门槛需 {row['min_bps'] / 100:.2f}%，"
                            f"实际约 {actual_floor / 100:.2f}%）")})
        if gate['after_timeout_ms'] > gate['max_after_timeout_ms']:
            pool_cost = {name: row['after_timeout_ms']
                        for name, row in pair['result_pools'].items()
                        if row['after_timeout_ms'] > 0}
            counterexamples.append({
                'kind': 'after_timeout_slots',
                'after_timeout_ms': gate['after_timeout_ms'],
                'max_after_timeout_ms': gate['max_after_timeout_ms'],
                'over_ms': gate['after_timeout_ms'] - gate['max_after_timeout_ms'],
                'pools': pool_cost,
                'message': (f"超时后槽位毫秒合计 {gate['after_timeout_ms']} 超过上界 "
                            f"{gate['max_after_timeout_ms']}（超出 "
                            f"{gate['after_timeout_ms'] - gate['max_after_timeout_ms']} 槽位毫秒）")})
    elif gate['status'] == 'unknown':
        gaps = [{'class': row['key'], 'total': row['total']}
                for row in gate['classes'] if row['status'] == 'unknown']
    return counterexamples, gaps


def evaluate_pair(scenario, scenario_id, policy, limits, window_ms, tier):
    """执行一次完整复演并完成门槛判定，返回精简但可核对的成对证据。"""
    trial = tier_replay(scenario, policy, window_ms, tier)
    result = trial['result']
    gate = assess(result, limits)
    summary = plan_summary(trial['plan'])
    blocked = sum(w['blocked'] for w in summary['windows'])
    pair = {
        'scenario_id': scenario_id,
        'scenario_label': scenario['label'],
        'tier': tier,
        'gate_status': gate['status'],
        'gate': gate,
        'window_plan': summary,
        'windows': len(summary['windows']),
        'admitted': sum(w['admitted'] for w in summary['windows']),
        'blocked': blocked,
        'blocked_keys': summary['blocked_keys'],
        'counts': result['counts'],
        'result_pools': result['pools'],
    }
    counterexamples, gaps = _counterexamples(pair)
    pair['counterexamples'] = counterexamples
    pair['evidence_gaps'] = gaps
    return pair


def _tier_status(pairs, recording_count):
    statuses = [pair['gate_status'] for pair in pairs]
    if any(status == 'fail' for status in statuses):
        return 'falsified'
    if len(pairs) == recording_count and all(status == 'pass' for status in statuses):
        return 'safe'
    if len(pairs) == recording_count and any(status == 'unknown' for status in statuses):
        return 'missing_evidence'
    return 'unconfirmed'


def _group_ranges(values):
    """把有序整数集合切成连续区间。"""
    if not values:
        return []
    ranges = []
    start = previous = values[0]
    for value in values[1:]:
        if value == previous + 1:
            previous = value
            continue
        ranges.append({'tier_min': start, 'tier_max': previous})
        start = previous = value
    ranges.append({'tier_min': start, 'tier_max': previous})
    return ranges


def run_sweep(scenarios, spec):
    """对已加载的录制列表执行预算化档位扫描并生成决策报告。"""
    ids = spec['scenario_ids']
    window_ms = spec['window_ms']
    tier_min, tier_max = spec['tier_min'], spec['tier_max']
    tiers = list(range(tier_min, tier_max + 1))
    recording_count = len(scenarios)

    # 执行前按每份录制校验策略覆盖与门槛类集合，错误在任何复演前拒绝。
    normalized_policies = []
    limits_keys = {row['key'] for row in parse_limits(spec['limits'])['timely']}
    for scenario in scenarios:
        normalized_policies.append(normalize_policy(spec['policy'], scenario))
        scenario_classes = {row['key'] for row in scenario['classes']}
        if limits_keys != scenario_classes:
            raise Invalid('及时率门槛须恰好覆盖所选每份录制的所有请求类')

    total_pairs = len(tiers) * recording_count
    requested_budget = spec['max_replays']
    cap = total_pairs if requested_budget is None else min(requested_budget, total_pairs)
    schedule = [(tier, index) for tier in tiers for index in range(recording_count)]
    planned = schedule[:cap]

    tier_pairs = {tier: [] for tier in tiers}
    executed = 0
    for tier, index in planned:
        pair = evaluate_pair(scenarios[index], ids[index], normalized_policies[index],
                             spec['limits'], window_ms, tier)
        tier_pairs[tier].append(pair)
        executed += 1

    tier_reports = []
    for tier in tiers:
        pairs = tier_pairs[tier]
        status = _tier_status(pairs, recording_count)
        tier_report = {
            'tier': tier,
            'status': status,
            'evaluated_recordings': len(pairs),
            'total_recordings': recording_count,
            'recordings': [
                {'scenario_id': pair['scenario_id'], 'scenario_label': pair['scenario_label'],
                 'gate_status': pair['gate_status'], 'admitted': pair['admitted'],
                 'blocked': pair['blocked'], 'windows': pair['windows'],
                 'after_timeout_ms': pair['gate']['after_timeout_ms'],
                 'max_after_timeout_ms': pair['gate']['max_after_timeout_ms'],
                 'classes': pair['gate']['classes'], 'counts': pair['counts'],
                 'counterexamples': pair['counterexamples'],
                 'evidence_gaps': pair['evidence_gaps'],
                 'blocked_keys': pair['blocked_keys']}
                for pair in pairs],
        }
        tier_reports.append(tier_report)

    safe_tiers = [report['tier'] for report in tier_reports if report['status'] == 'safe']
    falsified_tiers = [report['tier'] for report in tier_reports if report['status'] == 'falsified']
    missing_tiers = [report['tier'] for report in tier_reports if report['status'] == 'missing_evidence']
    unconfirmed_tiers = [report['tier'] for report in tier_reports if report['status'] == 'unconfirmed']

    recommended_tier = safe_tiers[-1] if safe_tiers else None
    recommendation = None
    if recommended_tier is not None:
        report = next(item for item in tier_reports if item['tier'] == recommended_tier)
        recommendation = {
            'tier': recommended_tier,
            'safe_tiers': safe_tiers,
            'reason': '该档位在全部所选录制上，逐类及时率与超时后槽位毫秒均达到门槛',
            'recordings': [
                {'scenario_id': row['scenario_id'], 'scenario_label': row['scenario_label'],
                 'gate_status': row['gate_status'], 'classes': row['classes'],
                 'after_timeout_ms': row['after_timeout_ms'],
                 'max_after_timeout_ms': row['max_after_timeout_ms']}
                for row in report['recordings']],
        }

    falsified = []
    for report in tier_reports:
        if report['status'] != 'falsified':
            continue
        counterexamples = []
        for row in report['recordings']:
            for example in row['counterexamples']:
                counterexamples.append(dict(example,
                                           scenario_id=row['scenario_id'],
                                           scenario_label=row['scenario_label']))
        falsified.append({'tier': report['tier'],
                          'evaluated_recordings': report['evaluated_recordings'],
                          'counterexamples': counterexamples})

    missing_evidence = []
    for report in tier_reports:
        if report['status'] != 'missing_evidence':
            continue
        gaps = [{'scenario_id': row['scenario_id'], 'scenario_label': row['scenario_label'],
                 'classes': row['evidence_gaps']}
                for row in report['recordings'] if row['evidence_gaps']]
        missing_evidence.append({'tier': report['tier'], 'gaps': gaps})

    unconfirmed_ranges = []
    for span in _group_ranges(unconfirmed_tiers):
        span_tiers = range(span['tier_min'], span['tier_max'] + 1)
        evaluated_pairs = sum(len(tier_pairs[tier]) for tier in span_tiers)
        unconfirmed_ranges.append(dict(span, evaluated_pairs=evaluated_pairs,
                                       total_pairs=len(span_tiers) * recording_count,
                                       reason='复演预算截断，该区间内尚有录制×档位未执行'))

    search_complete = executed == total_pairs
    if recommended_tier is not None:
        higher_possible = any(report['status'] == 'unconfirmed'
                             for report in tier_reports if report['tier'] > recommended_tier)
    else:
        higher_possible = bool(unconfirmed_tiers)

    return {
        'kind': 'ebb-tier-sweep-v1',
        'window_ms': window_ms,
        'tier_min': tier_min,
        'tier_max': tier_max,
        'scenario_ids': ids,
        'recordings': [{'id': ids[index], 'label': scenario['label'],
                        'request_count': len(scenario['requests']),
                        'class_keys': [row['key'] for row in scenario['classes']],
                        'pool_keys': [row['key'] for row in scenario['pools']]}
                       for index, scenario in enumerate(scenarios)],
        'budget': {'requested_limit': requested_budget, 'limit': cap,
                   'used': executed, 'total_pairs': total_pairs,
                   'distinct_pairs': executed, 'complete': search_complete,
                   'schedule': 'tier-ascending-then-recording-order'},
        'tiers': tier_reports,
        'summary': {'safe_tiers': safe_tiers, 'falsified_tiers': falsified_tiers,
                    'missing_evidence_tiers': missing_tiers,
                    'unconfirmed_tiers': unconfirmed_tiers},
        'recommendation': recommendation,
        'falsified': falsified,
        'missing_evidence': missing_evidence,
        'unconfirmed_ranges': unconfirmed_ranges,
        'search_complete': search_complete,
        'higher_tier_possible': higher_possible,
        'range_note': ('已覆盖请求的整个档位区间，区间内更高档位均已有结论'
                       if search_complete else
                       '预算未覆盖整个网格，不能排除区间内存在更高的安全档位'),
    }


def sweep_digest(report):
    return digest(report)
