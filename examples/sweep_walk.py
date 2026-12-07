"""档位试算的有界生产流程检查：真实 HTTP 入口 + 两组验证录制。

运行：``python3 -m examples.sweep_walk``

覆盖：
- 入口尖峰组：小档被及时率拒绝（拦截计入分母）、中档非连续合格档 {5,7}、
  档 6 被超时后占槽拒绝、大档 N=8..16 被后台占槽拒绝；
- 下游降容组：小档及时率拒绝、中间连续安全带 {6..9}、大档 N=10..18 仅因
  超时后槽位毫秒超限被拒；
- 预算按“同一档位×录制算一次”计数，截断后给出最高有证据安全档、证伪反例、
  未确认区间与“是否还可能有更高档”标志；
- 多录制网格计数、空样本缺证、输入边界 400/404、报告确定性、页面与静态资源。
"""
import json
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ebbguard.identity import decode, encoded  # noqa: E402
from ebbguard.scenarios import normalize_scenario  # noqa: E402
from ebbguard.tiering import tier_replay  # noqa: E402
from examples.walk import instance  # noqa: E402

TRIAL_DIR = ROOT / 'examples' / 'trials'
CHECKS = 0


def check(condition, message):
    global CHECKS
    if not condition:
        raise AssertionError(message)
    CHECKS += 1


def call(base, route, data=None, status=200, timeout=30):
    body = encoded(data) if data is not None else None
    request = Request(base + '/api/ebb/' + route, data=body,
                      headers={'Content-Type': 'application/json'})
    try:
        with urlopen(request, timeout=timeout) as response:
            actual, payload = response.status, decode(response.read())
    except HTTPError as response:
        actual, payload = response.code, decode(response.read())
    if actual != status:
        raise RuntimeError(f'{route} 返回 {actual}，预期 {status}：{payload.get("error", "")}')
    return payload


def get(base, route, timeout=10):
    with urlopen(base + '/api/ebb/' + route, timeout=timeout) as response:
        return decode(response.read())


def get_text(base, route, timeout=10):
    with urlopen(base + route, timeout=timeout) as response:
        return response.status, response.read().decode('utf-8')


def load_pack(pack_id):
    pack = json.loads((TRIAL_DIR / f'{pack_id}.json').read_text(encoding='utf-8'))
    return pack


def payload_for(pack, ids, budget='__unset__'):
    return {'scenario_ids': ids, 'window_ms': pack['window_ms'],
            'tier_min': pack['tier_min'], 'tier_max': pack['tier_max'],
            'policy': pack['policy'], 'limits': pack['limits'],
            'max_replays': pack['max_replays'] if budget == '__unset__' else budget}


def tier(report, number):
    return next(row for row in report['tiers'] if row['tier'] == number)


def recording(report, number, index=0):
    return tier(report, number)['recordings'][index]


def admit_pack(base, pack):
    ids = []
    for scenario in pack['scenarios']:
        recorded = call(base, 'scenarios', scenario, 201)
        check(recorded['id'] == call(base, 'scenarios', scenario, 201)['id'],
              '同一份录制重复收录应返回同一内容摘要')
        ids.append(recorded['id'])
    return ids


def direct_engine_semantics(spike):
    """直接核对档位计划与生命周期：被挡无尝试、同拍按标识定序。"""
    scenario = normalize_scenario(spike['scenarios'][0])
    plan1 = tier_replay(scenario, spike['policy'], spike['window_ms'], 1)['plan']
    window = plan1['windows'][0]
    check(window['start'] == 0 and window['end'] == 20 and window['total'] == 16,
          '固定窗应为 [0,20) 且含全部 16 个同拍尖峰')
    check(window['admitted'] == 1 and window['blocked'] == 15, 'N=1 每窗放行 1 个、拦截 15 个')
    check([e['key'] for e in window['requests'][:3]] == ['s01', 's02', 's03'],
          '同拍到达沿用 (时刻, 请求标识) 次序')
    result = tier_replay(scenario, spike['policy'], spike['window_ms'], 1)['result']
    by_key = {row['key']: row for row in result['requests']}
    check(by_key['s01']['result'] == 'ok' and len(by_key['s01']['attempts']) >= 1,
          '放行请求按原策略产生尝试并执行')
    for key in [f's{i:02d}' for i in range(2, 17)]:
        check(by_key[key]['result'] == 'entry_blocked' and by_key[key]['attempts'] == [],
              f'被挡请求 {key} 必须终结为 entry_blocked 且不产生尝试')
    check(result['counts']['spike']['entry_blocked'] == 15
          and sum(result['counts']['spike'].values()) == 16,
          '被挡请求仍在该类分母计数内')
    plan3 = tier_replay(scenario, spike['policy'], spike['window_ms'], 3)['plan']
    check([e['key'] for e in plan3['windows'][0]['requests'] if e['admitted']] ==
          ['s01', 's02', 's03'], 'N=3 放行同拍次序的前三个原始请求')
    print('引擎口径 · 固定窗、同拍次序、被挡无尝试且计入分母已直接核对')


def verify_spike_group(base, spike, ids):
    primary = ids[0]
    full = call(base, 'sweeps', payload_for(spike, [primary]), 200)
    check(full['kind'] == 'ebb-tier-sweep-v1', '试算报告类型标识')
    check(full['budget']['used'] == 16 and full['budget']['total_pairs'] == 16
          and full['budget']['complete'] is True, '尖峰主录制全量 16 个档位各一次复演')
    check(full['summary']['safe_tiers'] == [5, 7], '尖峰录制合格档位必须是不连续的 [5,7]')
    check(full['recommendation'] is not None and full['recommendation']['tier'] == 7,
          '最高有证据安全档位应为 7（而非单调假设下的边界）')
    check(full['higher_tier_possible'] is False and full['search_complete'] is True,
          '全量复演后区间内更高档位均已有结论')
    check(full['summary']['falsified_tiers'] ==
          [1, 2, 3, 4, 6, 8, 9, 10, 11, 12, 13, 14, 15, 16], '尖峰组证伪档位集合')
    for n in (1, 2, 3, 4):
        rec = recording(full, n)
        check(rec['gate_status'] == 'fail' and rec['blocked'] == 16 - n,
              f'小档 N={n} 应被及时率拒绝且拦截数正确')
        ce = next(e for e in rec['counterexamples'] if e['kind'] == 'timely')
        cls = next(c for c in rec['classes'] if c['key'] == 'spike')
        check(cls['total'] == 16 and cls['min_bps'] == 3000 and cls['status'] == 'fail',
              '及时率分母包含全部 16 个原始请求（含被挡）')
        check(ce['ok'] == n and cls['ok'] == n, f'N={n} 及时数等于放行的前 {n} 个请求')
    check(recording(full, 1)['classes'][0]['ok'] == 1, 'N=1 仅 1 个请求及时')
    t6 = recording(full, 6)
    check(t6['gate_status'] == 'fail' and [e['kind'] for e in t6['counterexamples']]
          == ['after_timeout_slots'], 'N=6 恰被后台占槽拒绝（夹在两个合格档之间）')
    slot6 = next(e for e in t6['counterexamples'] if e['kind'] == 'after_timeout_slots')
    check(slot6['after_timeout_ms'] == 12 and slot6['max_after_timeout_ms'] == 10
          and slot6['over_ms'] == 2, 'N=6 反例口径为 12 > 10 槽位毫秒')
    check(recording(full, 5)['gate_status'] == 'pass'
          and recording(full, 7)['gate_status'] == 'pass', 'N=5 与 N=7 均通过（非连续）')
    for n in (8, 16):
        rec = recording(full, n)
        ce = next(e for e in rec['counterexamples'] if e['kind'] == 'after_timeout_slots')
        check(ce['after_timeout_ms'] == 14 and ce['over_ms'] == 4
              and ce['pools'] == {'index': 14}, f'大档 N={n} 被 index 池超时后占槽拒绝')
    fals6 = next(item for item in full['falsified'] if item['tier'] == 6)
    check(fals6['counterexamples'][0]['scenario_label'] == spike['scenarios'][0]['label'],
          '证伪档位反例必须标注具体录制')

    # 预算 5：只执行 N=1..5
    b5 = call(base, 'sweeps', payload_for(spike, [primary], budget=5), 200)
    check(b5['budget']['used'] == 5 and b5['budget']['limit'] == 5
          and b5['budget']['requested_limit'] == 5 and b5['budget']['complete'] is False,
          '预算 5 应恰好执行 5 次完整复演')
    check(b5['recommendation']['tier'] == 5 and b5['summary']['safe_tiers'] == [5],
          '预算截断时最高有证据安全档为已复演的 N=5')
    check(b5['summary']['falsified_tiers'] == [1, 2, 3, 4], '预算内证伪档位只有 1..4')
    check(tier(b5, 6)['evaluated_recordings'] == 0
          and tier(b5, 6)['status'] == 'unconfirmed', 'N=6 尚未复演')
    rng = b5['unconfirmed_ranges']
    check(len(rng) == 1 and rng[0]['tier_min'] == 6 and rng[0]['tier_max'] == 16
          and rng[0]['evaluated_pairs'] == 0 and rng[0]['total_pairs'] == 11,
          '未确认范围应为连续区间 N=6..16 且无已复演对')
    check(b5['higher_tier_possible'] is True, '预算未覆盖高档时必须标明仍可能有更高档')

    # 预算 7：覆盖到 N=7，临时证伪 N=6 后重新发现 N=7 合格
    b7 = call(base, 'sweeps', payload_for(spike, [primary], budget=7), 200)
    check(b7['budget']['used'] == 7 and b7['recommendation']['tier'] == 7,
          '预算 7 时推荐应推进到 N=7')
    check(b7['summary']['safe_tiers'] == [5, 7]
          and b7['summary']['falsified_tiers'] == [1, 2, 3, 4, 6],
          '预算扩大后 N=6 成为带反例的证伪档，N=7 重新合格')
    check(b7['unconfirmed_ranges'][0]['tier_min'] == 8
          and b7['unconfirmed_ranges'][0]['tier_max'] == 16
          and b7['higher_tier_possible'] is True, '剩余未确认 N=8..16 且更高档仍可能')
    b100 = call(base, 'sweeps', payload_for(spike, [primary], budget=100), 200)
    check(b100['budget']['limit'] == 16 and b100['budget']['used'] == 16
          and b100['budget']['complete'] is True, '预算超过网格时按总对数全量执行')

    # 整组两份录制一起试算：同档必须两份都过才推荐
    pack_report = call(base, 'sweeps', payload_for(spike, ids), 200)
    check(pack_report['budget']['used'] == 32 and pack_report['budget']['total_pairs'] == 32,
          '两份录制 × 16 档 = 32 次复演')
    check(pack_report['recommendation']['tier'] == 7
          and pack_report['summary']['safe_tiers'] == [5, 7],
          '整组推荐取两份录制的共同合格档，仍为非连续 {5,7} 中的最高档 7')
    check(all(row['total_recordings'] == 2 for row in pack_report['tiers']),
          '每个档位都应显示两份录制的覆盖情况')
    labels = {r['scenario_label'] for r in tier(pack_report, 7)['recordings']}
    check(labels == {s['label'] for s in spike['scenarios']}, '推荐档证据须包含每份录制')
    print('入口尖峰组 · 小档及时率拒绝、非连续 {5,7}、N=6 与大档占槽反例、预算推进均通过')


def verify_downstream_group(base, down, ids):
    primary = ids[0]
    report = call(base, 'sweeps', payload_for(down, [primary]), 200)
    check(report['summary']['safe_tiers'] == [6, 7, 8, 9], '下游主录制安全带应为连续 [6..9]')
    check(report['recommendation']['tier'] == 9, '下游组最高安全档为 9')
    check(report['summary']['falsified_tiers'] ==
          [1, 2, 3, 4, 5, 10, 11, 12, 13, 14, 15, 16, 17, 18], '下游组证伪档位集合')
    for n in (1, 3, 5):
        rec = recording(report, n)
        check(rec['gate_status'] == 'fail'
              and any(e['kind'] == 'timely' for e in rec['counterexamples']),
              f'下游组小档 N={n} 被及时率拒绝（尖峰拦截分母）')
    t10 = recording(report, 10)
    check(t10['gate_status'] == 'fail'
          and [e['kind'] for e in t10['counterexamples']] == ['after_timeout_slots'],
          '下游组大档 N=10 在及时率仍通过时被后台占槽单独拒绝')
    cls10 = next(c for c in t10['classes'] if c['key'] == 'down')
    check(cls10['status'] == 'pass' and cls10['ok'] == 8 and cls10['total'] == 18,
          'N=10 各类及时率已过，反例只来自占槽口径')
    slot10 = next(e for e in t10['counterexamples'] if e['kind'] == 'after_timeout_slots')
    check(slot10['after_timeout_ms'] == 16 and slot10['max_after_timeout_ms'] == 15
          and slot10['over_ms'] == 1, 'N=10 占槽 16 > 门槛 15')
    t18 = recording(report, 18)
    slot18 = next(e for e in t18['counterexamples'] if e['kind'] == 'after_timeout_slots')
    check(slot18['after_timeout_ms'] == 21 and slot18['pools'] == {'index': 21},
          '全量放行 N=18 时重试波留下 21 槽位毫秒的后台占槽反例')
    check(recording(report, 9)['gate_status'] == 'pass'
          and recording(report, 9)['after_timeout_ms'] == 12, '安全带上沿 N=9 占槽 12 仍过门槛')

    pack_report = call(base, 'sweeps', payload_for(down, ids), 200)
    check(pack_report['budget']['used'] == 36 and pack_report['recommendation']['tier'] == 9
          and pack_report['summary']['safe_tiers'] == [6, 7, 8, 9],
          '下游整组两份录制 × 18 档 = 36 次，共同安全带 [6..9]、推荐 9')
    print('下游降容组 · 小档及时率拒绝与大档后台占槽拒绝同时出现，安全带 [6..9] 通过')


def verify_multi_recording_budget(base):
    def tiny(label, prefix):
        return {'label': label, 'span': 30,
                'pools': [{'key': 'p', 'slots': 2, 'windows': []}],
                'classes': [{'key': 'q', 'label': '小类', 'deadline': 30, 'route': ['p']}],
                'requests': [{'key': f'{prefix}{i}', 'class': 'q', 'at': 0,
                              'work': [1 + (i % 2)]} for i in range(1, 7)]}
    policy = {'label': '多录制预算策略',
              'queues': [{'key': 'p', 'waiting': 10}],
              'retries': [{'key': 'q', 'limit': 2, 'timeout': 10, 'backoff': 1}]}
    limits = {'timely': [{'key': 'q', 'min_bps': 0}], 'max_after_timeout_ms': 100000}
    a = call(base, 'scenarios', tiny('多录制 A', 'a'), 201)['id']
    b = call(base, 'scenarios', tiny('多录制 B', 'b'), 201)['id']
    payload = {'scenario_ids': [a, b], 'window_ms': 5, 'tier_min': 1, 'tier_max': 8,
               'policy': policy, 'limits': limits, 'max_replays': 3}
    report = call(base, 'sweeps', payload, 200)
    check(report['budget']['used'] == 3 and report['budget']['distinct_pairs'] == 3
          and report['budget']['total_pairs'] == 16 and report['budget']['complete'] is False,
          '预算 3 按 (档位,录制) 去重计数，网格共 16 对')
    check(tier(report, 1)['evaluated_recordings'] == 2
          and tier(report, 2)['evaluated_recordings'] == 1
          and tier(report, 2)['status'] == 'unconfirmed'
          and tier(report, 3)['evaluated_recordings'] == 0,
          '确定调度次序为档位升序、同档按录制顺序，预算切在 N=2 第一份录制后')
    rng = report['unconfirmed_ranges']
    check(len(rng) == 1 and rng[0]['tier_min'] == 2 and rng[0]['tier_max'] == 8
          and rng[0]['evaluated_pairs'] == 1 and rng[0]['total_pairs'] == 14,
          '部分复演的 N=2 与未复演的 N=3..8 合并为未确认区间 [2,8]')
    payload['max_replays'] = None
    full = call(base, 'sweeps', payload, 200)
    check(full['budget']['used'] == 16 and full['recommendation']['tier'] == 8
          and full['summary']['safe_tiers'] == list(range(1, 9)),
          '两份轻松录制全档通过时推荐区间最高档 8')
    print('多录制预算 · 同档录制各算一次、部分覆盖与区间汇总正确')


def verify_empty_sample_and_errors(base):
    scenario = {'label': '空样本类试算录制', 'span': 20,
                'pools': [{'key': 'p', 'slots': 2, 'windows': []}],
                'classes': [{'key': 'q', 'label': '有样本类', 'deadline': 20, 'route': ['p']},
                            {'key': 'empty', 'label': '零样本类', 'deadline': 20, 'route': ['p']}],
                'requests': [{'key': 'e1', 'class': 'q', 'at': 0, 'work': [2]},
                             {'key': 'e2', 'class': 'q', 'at': 1, 'work': [2]}]}
    policy = {'label': '空样本策略',
              'queues': [{'key': 'p', 'waiting': 5}],
              'retries': [{'key': 'q', 'limit': 1, 'timeout': 5, 'backoff': 1},
                          {'key': 'empty', 'limit': 1, 'timeout': 5, 'backoff': 1}]}
    limits = {'timely': [{'key': 'q', 'min_bps': 5000},
                         {'key': 'empty', 'min_bps': 0}], 'max_after_timeout_ms': 10}
    sid = call(base, 'scenarios', scenario, 201)['id']
    report = call(base, 'sweeps', {'scenario_ids': [sid], 'window_ms': 5, 'tier_min': 1,
                                  'tier_max': 3, 'policy': policy, 'limits': limits,
                                  'max_replays': None}, 200)
    check(report['summary']['missing_evidence_tiers'] == [1, 2, 3]
          and report['recommendation'] is None, '零样本类使所有档位缺证且不得推荐')
    check(all(any(g['classes'] and g['classes'][0]['class'] == 'empty'
                  for g in item['gaps']) for item in report['missing_evidence']),
          '缺证清单标明零样本类 empty')

    bad_limits = {'timely': [{'key': 'q', 'min_bps': 5000}], 'max_after_timeout_ms': 10}
    call(base, 'sweeps', {'scenario_ids': [sid], 'window_ms': 5, 'tier_min': 1, 'tier_max': 3,
                          'policy': policy, 'limits': bad_limits, 'max_replays': None}, 400)
    bad_policy = dict(policy, retries=[r for r in policy['retries'] if r['key'] == 'q'])
    call(base, 'sweeps', {'scenario_ids': [sid], 'window_ms': 5, 'tier_min': 1, 'tier_max': 3,
                          'policy': bad_policy, 'limits': limits, 'max_replays': None}, 400)
    call(base, 'sweeps', {'scenario_ids': ['0' * 64], 'window_ms': 5, 'tier_min': 1, 'tier_max': 3,
                          'policy': policy, 'limits': limits, 'max_replays': None}, 404)
    call(base, 'sweeps', {'scenario_ids': ['not-an-address'], 'window_ms': 5, 'tier_min': 1,
                          'tier_max': 3, 'policy': policy, 'limits': limits,
                          'max_replays': None}, 400)
    base_payload = {'scenario_ids': [sid], 'policy': policy, 'limits': limits}
    call(base, 'sweeps', dict(base_payload, window_ms=0, tier_min=1, tier_max=3,
                              max_replays=None), 400)
    call(base, 'sweeps', dict(base_payload, window_ms=5, tier_min=5, tier_max=2,
                              max_replays=None), 400)
    call(base, 'sweeps', dict(base_payload, window_ms=5, tier_min=1, tier_max=401,
                              max_replays=None), 400)
    call(base, 'sweeps', dict(base_payload, scenario_ids=[], window_ms=5, tier_min=1,
                              tier_max=3, max_replays=None), 400)
    print('缺证与边界 · 空样本不推荐、门槛/策略漏类与非法整数获拒、未知录制 404')


def verify_ui_and_samples(base, spike, down):
    status, html = get_text(base, '/')
    check(status == 200 and '入口放量档位试算' in html and 'tier.js' in html
          and 'tier.css' in html and 'href="#tier"' in html, '工作台首页包含档位试算入口与资源')
    for asset in ('/assets/tier.js', '/assets/tier.css'):
        status, body = get_text(base, asset)
        check(status == 200 and len(body) > 50, f'静态资源 {asset} 可读取')
    status, js = get_text(base, '/assets/tier.js')
    check("api('sweeps'" in js and 'trial-samples' in js, '前端模块调用新试算接口与样例包接口')
    samples = get(base, 'trial-samples')
    ids = {pack['id'] for pack in samples['packs']}
    check(ids == {'entry-spike', 'downstream-degrade'}, '内置两组试算录制包经同源接口发布')


def verify_determinism(base, spike, spike_ids):
    payload = payload_for(spike, [spike_ids[0]])
    first = call(base, 'sweeps', payload, 200)
    second = call(base, 'sweeps', payload, 200)
    check(json.dumps(first, sort_keys=True, ensure_ascii=False) ==
          json.dumps(second, sort_keys=True, ensure_ascii=False), '同参数试算报告确定可复算')
    print('确定性 · 同录制同档位区间两次试算报告一致')


def main():
    spike = load_pack('spike')
    down = load_pack('downstream')
    direct_engine_semantics(spike)
    with __import__('tempfile').TemporaryDirectory(prefix='ebb-tier-walk-') as work:
        from pathlib import Path as P
        with instance(P(work) / 'tier.sqlite3') as base:
            verify_ui_and_samples(base, spike, down)
            spike_ids = admit_pack(base, spike)
            down_ids = admit_pack(base, down)
            check(len(spike_ids) == 2 and len(down_ids) == 2, '两组各收录两份录制')
            verify_spike_group(base, spike, spike_ids)
            verify_downstream_group(base, down, down_ids)
            verify_multi_recording_budget(base)
            verify_empty_sample_and_errors(base)
            verify_determinism(base, spike, spike_ids)
    print(f'档位试算工作流全部通过（{CHECKS} 项断言）。')


if __name__ == '__main__':
    main()
