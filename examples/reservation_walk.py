"""保留配额 + 借槽调度的可复算验证（r005）。

运行方式（在仓库根目录）：

    python3 -m examples.reservation_walk

也可以直接：

    python3 examples/reservation_walk.py

脚本用同一套整数毫秒时钟核对四组事实：

1. 同拍三重事件：借槽完成、保护请求到达、容量降容恰好落在同一拍，
   验证同拍次序（先交割、再降容、后到达，拍末分派保护优先）与在途借用跑完；
2. 短任务通过借用双闸，值得借；
3. 超长任务被“单次借用时长”拒绝；跨降容边、释放风险大的任务被
   “下一拍保护额外等待”拒绝（拒绝后仍按普通容量 FIFO 跑完）；
4. 保留配额按当前容量封顶；另含旧口径 FIFO 边界复算、域校验拒绝和
   真实 HTTP 入口 + 交接包复算。

未配置 protection 的策略与历史交接包继续走 ebbguard.pools.Pool._settle_fifo
的原口径，examples.walk 的 11 项工作流保持不变。
"""
import json
import sys
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ebbguard.input_fields import Invalid  # noqa: E402
from ebbguard.policies import normalize_policy  # noqa: E402
from ebbguard.runs import run_record  # noqa: E402
from ebbguard.scenarios import normalize_scenario  # noqa: E402


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print('  ✓ ' + message)


def run(scenario, policy):
    # 与 HTTP 收录后复演同一路径：先规范化录制（请求按 (at, key) 排序），再复演。
    normalized = normalize_scenario(deepcopy(scenario))
    record = run_record(normalized, deepcopy(policy))
    return record['result']


def request_row(result, key):
    return next(row for row in result['requests'] if row['key'] == key)


def events_at(result, at, action=None, request=None, pool=None):
    out = [e for e in result['events'] if e['at'] == at]
    if action is not None:
        out = [e for e in out if e['event'] == action]
    if request is not None:
        out = [e for e in out if e.get('request') == request]
    if pool is not None:
        out = [e for e in out if e.get('pool') == pool]
    return out


def first_event(result, action, request=None, at=None):
    for event in result['events']:
        if event['event'] != action:
            continue
        if request is not None and event.get('request') != request:
            continue
        if at is not None and event['at'] != at:
            continue
        return event
    raise AssertionError(f'缺少事件 {action} request={request} at={at}')


# ---------------------------------------------------------------------------
# 场景一：同一拍恰好发生 借槽完成 + 保护请求到达 + 降容
# ---------------------------------------------------------------------------

TRIPLE_SCENARIO = {
    'label': '同拍借槽完成·保护到达·降容',
    'span': 20,
    'pools': [
        {'key': 'p', 'slots': 4,
         'windows': [{'start': 6, 'end': 20, 'slots': 3}]},
    ],
    'classes': [
        {'key': 'hot', 'label': '交互类', 'deadline': 100, 'route': ['p']},
        {'key': 'cold', 'label': '离线回填', 'deadline': 100, 'route': ['p']},
    ],
    'requests': [
        # 两个长回填任务在 t=0 占满 2 个普通容量槽，跨 t=6 降容继续在途。
        {'key': 'n-long-1', 'class': 'cold', 'at': 0, 'work': [9]},
        {'key': 'n-long-2', 'class': 'cold', 'at': 0, 'work': [9]},
        # 短回填任务 t=3 到达：普通容量已满，借 1 个空保留槽，t=6 恰好完成。
        {'key': 'n-borrow', 'class': 'cold', 'at': 3, 'work': [3]},
        # t=6 同拍：借用完成（相位 0）→ 降容（相位 3，4→3）→ 保护请求到达（相位 4）。
        {'key': 'h-triple', 'class': 'hot', 'at': 6, 'work': [1]},
        # t=8 降容窗内两个保护请求争 1 个剩余新分派槽，形成可单独归因于降容的等待。
        {'key': 'h-w1', 'class': 'hot', 'at': 8, 'work': [1]},
        {'key': 'h-w2', 'class': 'hot', 'at': 8, 'work': [1]},
    ],
}

TRIPLE_POLICY = {
    'label': '保留配额·借槽双闸',
    'queues': [
        {'key': 'p', 'waiting': 8, 'protection': {
            'class': 'hot', 'reserve': 2,
            'max_borrow_ms': 10, 'max_extra_wait_ms': 5,
        }},
    ],
    'retries': [
        {'key': 'hot', 'limit': 1, 'timeout': 100, 'backoff': 1},
        {'key': 'cold', 'limit': 1, 'timeout': 100, 'backoff': 1},
    ],
}


def verify_triple():
    print('\n[1] 同拍三重事件：借槽完成 / 保护到达 / 降容')
    result = run(TRIPLE_SCENARIO, TRIPLE_POLICY)

    ended = {r['key']: (r['result'], r['ended']) for r in result['requests']}
    expected = {
        'n-long-1': ('ok', 9), 'n-long-2': ('ok', 9),
        'n-borrow': ('ok', 6), 'h-triple': ('ok', 7),
        'h-w1': ('ok', 9), 'h-w2': ('ok', 10),
    }
    check(ended == expected, f'六个请求终局与时刻全部符合预期：{ended}')

    # 普通队列内部保持原入队先后：t=0 两个同刻回填按标识次序分派。
    starts_t0 = [e for e in result['events']
                 if e['event'] == 'started' and e['at'] == 0]
    check([e['request'] for e in starts_t0] == ['n-long-1', 'n-long-2']
          and all(e['lane'] == 'common' for e in starts_t0),
          '普通队列 t=0 严格按入队先后分派 n-long-1 → n-long-2（common 车道）')

    # 借用发生在 t=3，车道为 reserve-borrow，风险事实可核对。
    borrow_started = first_event(result, 'started', 'n-borrow', at=3)
    check(borrow_started['lane'] == 'reserve-borrow'
          and borrow_started['quota'] == 2 and borrow_started['finish'] == 6,
          'n-borrow 在 t=3 借保留槽启动，车道 reserve-borrow，计划 t=6 释放')
    loan = borrow_started['borrow']
    check(loan['duration'] == 3 and loan['next_tick'] == 6 and loan['risk_ms'] == 0,
          f'借用闸口事实：时长 {loan["duration"]}，下一拍 {loan["next_tick"]}，'
          f'额外等待风险 {loan["risk_ms"]}（释放与下一拍同刻，同拍先交割）')

    # t=6 同拍四件关键事件的 seq 次序：借用交割 < 容量变化 < 保护到达 < 保护分派。
    seq_complete = first_event(result, 'completed_stage', 'n-borrow', at=6)['seq']
    capacity = events_at(result, 6, action='capacity', pool='p')[0]
    seq_capacity = capacity['seq']
    seq_arrival = first_event(result, 'arrival', 'h-triple', at=6)['seq']
    p_started = first_event(result, 'started', 'h-triple', at=6)
    seq_p_start = p_started['seq']
    check(seq_complete < seq_capacity < seq_arrival < seq_p_start,
          f't=6 同拍次序正确：借槽完成#{seq_complete} → 降容#{seq_capacity} '
          f'→ 保护到达#{seq_arrival} → 保护优先分派#{seq_p_start}')
    check(capacity['slots'] == 3 and capacity['busy'] == 2,
          f'降容事件读数：容量 {capacity["slots"]}、在途 {capacity["busy"]}'
          '（借用已交割，两个跨降容长任务仍在途）')
    check(p_started['lane'] == 'reserve-p' and p_started['quota'] == 2
          and p_started['finish'] == 7,
          '拍末释放容量先补给 h-triple，以 reserve-p 车道在 t=6 启动、t=7 完成')

    # 样本轨迹：槽位/占用/等待以及保留与借用计数。
    samples = [(s['at'], s['slots'], s['busy'], s['waiting'])
               for s in result['samples']['p']]
    expected_samples = [
        (0, 4, 2, 0), (3, 4, 3, 0), (6, 3, 3, 0), (7, 3, 2, 0),
        (8, 3, 3, 1), (9, 3, 1, 0), (10, 3, 0, 0), (20, 4, 0, 0),
    ]
    check(samples == expected_samples, f'池样本轨迹精确匹配：{samples}')
    s8 = next(s for s in result['samples']['p'] if s['at'] == 8)
    check(s8['reserved'] == 2 and s8['borrowed'] == 0
          and s8['protected_waiting'] == 1 and s8['normal_waiting'] == 0,
          't=8 样本：有效保留 2、在途借用 0、保护等待 1、普通等待 0')

    stats = result['reservations']['p']
    check(stats['borrows_granted'] == 1 and stats['borrow_starts'] == 1
          and stats['protected_starts'] == 3 and stats['common_starts'] == 2
          and stats['borrows_denied'] == {},
          f'池调度统计：{stats}')

    # 在途借用与跨降容长任务都跑到结束，物理片段完整。
    holds = {(h['request'], h['start'], h['end']) for h in result['holds'] if h['pool'] == 'p'}
    check(('n-borrow', 3, 6) in holds, '借用片段 [3,6) 完整跑完，未被降容或保护到达抢占')
    long_holds = [h for h in result['holds'] if h['pool'] == 'p'
                  and h['request'] in ('n-long-1', 'n-long-2')]
    check(all(h['start'] == 0 and h['end'] == 9 and h['start'] < 6 < h['end']
              and h['after_timeout_ms'] == 0 for h in long_holds),
          '两个普通长任务 [0,9) 跨过 t=6 降容边，降容不中断在途工作')

    # 降容本身带来的等待单独说明：h-w2 t=8 到达、t=9 才分派，等 1ms；
    # 同期没有任何借用在途（唯一借用 t=6 已释放并立即服务 h-triple）。
    w1_start = first_event(result, 'started', 'h-w1')['at']
    w2_start = first_event(result, 'started', 'h-w2')['at']
    check(w1_start == 8 and w2_start == 9,
          f'h-w1 于 {w1_start} 分派、h-w2 于 {w2_start} 分派（h-w2 额外等待 1ms）')
    check(not any(e['event'] == 'started' and e.get('lane') == 'reserve-borrow'
                  and e['at'] >= 8 for e in result['events']),
          't=8 之后无在途/新发生借用，h-w2 的等待与借用无关')
    print('  · 归因说明：t=8 降容窗容量为 3，两个跨降容长任务仍占 2 槽，'
          '仅剩 1 个新分派槽，故两个同拍保护请求中 h-w2 等到 t=9 长任务交割；'
          '这 1ms 是降容（4→3）叠加在途工作造成的容量等待，不是借槽造成的额外等待。')
    return result


# ---------------------------------------------------------------------------
# 场景二：短任务值得借；超长任务与跨降容/高释放风险任务不符合借用条件
# ---------------------------------------------------------------------------

def borrow_policy(protection):
    return {
        'label': '借槽闸口',
        'queues': [{'key': 'q', 'waiting': 8, 'protection': protection}],
        'retries': [
            {'key': 'hot', 'limit': 1, 'timeout': 100, 'backoff': 1},
            {'key': 'cold', 'limit': 1, 'timeout': 100, 'backoff': 1},
        ],
    }


def two_class_pool(windows=None, slots=2):
    return {
        'label': '借槽闸口场景', 'span': 40,
        'pools': [{'key': 'q', 'slots': slots, 'windows': windows or []}],
        'classes': [
            {'key': 'hot', 'label': '交互类', 'deadline': 100, 'route': ['q']},
            {'key': 'cold', 'label': '离线回填', 'deadline': 100, 'route': ['q']},
        ],
    }


def verify_borrow_cases():
    print('\n[2] 借用条件：短任务获批；时长超限 / 跨降容风险被拒')

    # 2a 短任务：普通槽被 anchor 占满，短任务借保留槽，双闸均通过。
    short_scenario = two_class_pool()
    short_scenario['requests'] = [
        {'key': 'anchor', 'class': 'cold', 'at': 0, 'work': [20]},
        {'key': 'short', 'class': 'cold', 'at': 1, 'work': [2]},
    ]
    short_policy = borrow_policy({
        'class': 'hot', 'reserve': 1,
        'max_borrow_ms': 4, 'max_extra_wait_ms': 3})
    result = run(short_scenario, short_policy)
    started = first_event(result, 'started', 'short', at=1)
    check(started['lane'] == 'reserve-borrow' and started['finish'] == 3,
          '短任务 work=2 ≤ 单次借用上限 4，获批借槽，t=1 启动、t=3 释放')
    check(started['borrow']['risk_ms'] == 0,
          '短任务释放 t=3 早于下一拍 t=20（anchor 完成），保护额外等待风险为 0')
    check(request_row(result, 'short')['result'] == 'ok'
          and request_row(result, 'short')['ended'] == 3,
          '短任务借槽后按期完成（t=3）')
    check(result['reservations']['q']['borrows_granted'] == 1
          and result['reservations']['q']['borrows_denied'] == {},
          '统计：借用授予 1、拒绝 0')

    # 2b 超长任务：work=9 > max_borrow_ms=4，借用被时长闸拒绝；
    # 它仍在普通队列中，等 anchor t=20 释放普通槽后按原 FIFO 以 common 车道跑完。
    long_scenario = two_class_pool()
    long_scenario['requests'] = [
        {'key': 'anchor', 'class': 'cold', 'at': 0, 'work': [20]},
        {'key': 'longish', 'class': 'cold', 'at': 1, 'work': [9]},
    ]
    long_policy = borrow_policy({'class': 'hot', 'reserve': 1, 'max_borrow_ms': 4})
    result = run(long_scenario, long_policy)
    denied = first_event(result, 'borrow_denied', 'longish', at=1)
    check(denied['reason'] == 'borrow_duration' and denied['duration'] == 9
          and denied['limit_ms'] == 4,
          f'长任务借用被拒：reason={denied["reason"]}，时长 {denied["duration"]} '
          f'> 上限 {denied["limit_ms"]}')
    check(not [e for e in result['events']
               if e['event'] == 'started' and e.get('request') == 'longish' and e['at'] == 1],
          '拒绝当拍没有为 longish 启动任何槽位（保留槽不强行借出）')
    later = first_event(result, 'started', 'longish', at=20)
    check(later['lane'] == 'common' and later['finish'] == 29,
          '普通容量 t=20 释放后，longish 仍按普通队列 FIFO 以 common 车道启动至 t=29')
    check(request_row(result, 'longish')['result'] == 'ok'
          and request_row(result, 'longish')['ended'] == 29,
          '被拒借用的普通任务没有被丢弃，最终经普通容量完成')
    check(result['reservations']['q']['borrows_denied'] == {'borrow_duration': 1},
          '拒绝统计按原因记账：borrow_duration=1')

    # 2c 跨降容边、释放风险大：任务区间 [1,8) 跨过 t=5 降容边，
    # 下一拍（t=5 容量切换）若来保护请求，因本借用额外等待 8-5=3ms > 上限 2ms。
    risk_scenario = two_class_pool(windows=[{'start': 5, 'end': 30, 'slots': 1}])
    risk_scenario['requests'] = [
        {'key': 'anchor', 'class': 'cold', 'at': 0, 'work': [30]},
        {'key': 'risky', 'class': 'cold', 'at': 1, 'work': [7]},
    ]
    risk_policy = borrow_policy({
        'class': 'hot', 'reserve': 1,
        'max_borrow_ms': 20, 'max_extra_wait_ms': 2})
    result = run(risk_scenario, risk_policy)
    denied = first_event(result, 'borrow_denied', 'risky', at=1)
    check(denied['reason'] == 'protected_wait_risk'
          and denied['next_tick'] == 5 and denied['finish'] == 8
          and denied['risk_ms'] == 3 and denied['limit_ms'] == 2,
          f'跨降容任务借用被风险闸拒绝：下一拍 t={denied["next_tick"]}，'
          f'释放 t={denied["finish"]}，额外等待风险 {denied["risk_ms"]} '
          f'> 上限 {denied["limit_ms"]}')
    check(denied['finish'] > 5, '该任务计划占用区间确实跨过 t=5 降容边')
    later = first_event(result, 'started', 'risky', at=30)
    check(later['lane'] == 'common',
          '降容窗结束且 anchor 交割的 t=30，risky 经恢复后的普通容量启动（不借保留槽）')
    check(result['reservations']['q']['borrows_denied'] == {'protected_wait_risk': 1},
          '拒绝统计按原因记账：protected_wait_risk=1')


# ---------------------------------------------------------------------------
# 场景三：保留配额按当前容量封顶
# ---------------------------------------------------------------------------

def verify_quota_capping():
    print('\n[3] 保留配额按当前容量封顶')
    scenario = {
        'label': '配额封顶', 'span': 10,
        'pools': [{'key': 'cap', 'slots': 3,
                   'windows': [{'start': 2, 'end': 10, 'slots': 1}]}],
        'classes': [{'key': 'hot', 'label': '交互类', 'deadline': 100, 'route': ['cap']}],
        'requests': [
            {'key': 'h0', 'class': 'hot', 'at': 0, 'work': [1]},
            {'key': 'h2', 'class': 'hot', 'at': 2, 'work': [1]},
        ],
    }
    policy = {
        'label': '配额 3 遇降容封顶为 1',
        'queues': [{'key': 'cap', 'waiting': 4,
                    'protection': {'class': 'hot', 'reserve': 3}}],
        'retries': [{'key': 'hot', 'limit': 1, 'timeout': 100, 'backoff': 1}],
    }
    result = run(scenario, policy)
    s0 = first_event(result, 'started', 'h0', at=0)
    s2 = first_event(result, 'started', 'h2', at=2)
    check(s0['quota'] == 3 and s0['lane'] == 'reserve-p',
          '常态容量 3 时配额 3 全额生效')
    check(s2['quota'] == 1 and s2['lane'] == 'reserve-p',
          't=2 降容至 1 槽，同一配额按当前容量封顶为 1，保护仍优先分派')
    sample2 = next(s for s in result['samples']['cap'] if s['at'] == 2)
    check(sample2['reserved'] == 1 and sample2['slots'] == 1,
          f'样本读数 reserved={sample2["reserved"]}、slots={sample2["slots"]}')
    check(result['reservations']['cap']['quota_effective_min'] == 1,
          '池统计记录降容期间有效配额下限为 1（配额按当前容量封顶）')


# ---------------------------------------------------------------------------
# 场景四：配额已满时，保护类可使用释放出来的普通容量
# ---------------------------------------------------------------------------

def verify_protected_common_spill():
    print('\n[3b] 保留配额已满时保护请求使用普通容量')
    scenario = {
        'label': '保护溢出到普通容量', 'span': 12,
        'pools': [{'key': 'p', 'slots': 2, 'windows': []}],
        'classes': [
            {'key': 'hot', 'label': '交互类', 'deadline': 100, 'route': ['p']},
            {'key': 'cold', 'label': '离线回填', 'deadline': 100, 'route': ['p']},
        ],
        'requests': [
            # t=0 同拍：长保护 h-a 占保留槽（reserve-p，跑到 t=10）；
            # 短回填 n-anchor 占普通槽（common，t=2 释放）。
            {'key': 'h-a', 'class': 'hot', 'at': 0, 'work': [10]},
            {'key': 'n-anchor', 'class': 'cold', 'at': 0, 'work': [2]},
            # h-b t=1 到达时两槽皆忙，在保护队列等待。
            {'key': 'h-b', 'class': 'hot', 'at': 1, 'work': [1]},
        ],
    }
    policy = {
        'label': '配额 1 + 普通容量溢出',
        'queues': [{'key': 'p', 'waiting': 4,
                    'protection': {'class': 'hot', 'reserve': 1}}],
        'retries': [
            {'key': 'hot', 'limit': 1, 'timeout': 100, 'backoff': 1},
            {'key': 'cold', 'limit': 1, 'timeout': 100, 'backoff': 1},
        ],
    }
    result = run(scenario, policy)
    ha = first_event(result, 'started', 'h-a', at=0)
    na = first_event(result, 'started', 'n-anchor', at=0)
    check(ha['lane'] == 'reserve-p' and na['lane'] == 'common',
          't=0：h-a 占保留槽 reserve-p，n-anchor 占普通容量 common')
    hb = first_event(result, 'started', 'h-b', at=2)
    check(hb['at'] == 2 and hb['lane'] == 'common' and hb['quota'] == 1,
          't=2 普通槽随 n-anchor 释放，而配额仍被在途 h-a 占满；h-b 以 common 车道使用普通容量')
    check(request_row(result, 'h-b')['result'] == 'ok'
          and request_row(result, 'h-b')['ended'] == 3,
          '溢出到普通容量的 h-b 于 t=3 按期完成，未被长保留任务阻塞')
    check(request_row(result, 'h-a')['ended'] == 10
          and request_row(result, 'n-anchor')['ended'] == 2,
          '在途的 h-a 与 n-anchor 均按原耗时跑完，无抢占')


# ---------------------------------------------------------------------------
# 域校验：错误配置必须被拒绝
# ---------------------------------------------------------------------------

def verify_validation():
    print('\n[4] 保护配置域校验')
    base = deepcopy(TRIPLE_POLICY)
    bad_cases = [
        ('保护类不存在', {'class': 'ghost', 'reserve': 2}),
        ('配额超过常态槽位', {'class': 'hot', 'reserve': 9}),
        ('未知字段', {'class': 'hot', 'reserve': 2, 'bogus': 1}),
        ('缺少 reserve', {'class': 'hot'}),
        ('借用时长为 0', {'class': 'hot', 'reserve': 2, 'max_borrow_ms': 0}),
    ]
    for name, block in bad_cases:
        policy = deepcopy(base)
        policy['queues'][0]['protection'] = block
        try:
            normalize_policy(policy, TRIPLE_SCENARIO)
        except Invalid:
            print(f'  ✓ 错误配置被拒：{name}')
        else:
            raise AssertionError(f'错误配置未被拒绝：{name}')

    # 保护类路由不经过该池：录制里另有 z 池和 far 类。
    scenario = deepcopy(TRIPLE_SCENARIO)
    scenario['pools'].append({'key': 'z', 'slots': 1, 'windows': []})
    scenario['classes'].append({'key': 'far', 'label': '远类', 'deadline': 10, 'route': ['z']})
    policy = {
        'label': '错绑路由',
        'queues': [
            {'key': 'p', 'waiting': 8, 'protection': {'class': 'far', 'reserve': 1}},
            {'key': 'z', 'waiting': 2},
        ],
        'retries': [
            {'key': 'hot', 'limit': 1, 'timeout': 100, 'backoff': 1},
            {'key': 'cold', 'limit': 1, 'timeout': 100, 'backoff': 1},
            {'key': 'far', 'limit': 1, 'timeout': 10, 'backoff': 1},
        ],
    }
    try:
        normalize_policy(policy, scenario)
    except Invalid as exc:
        check('路由必须经过资源池' in str(exc), f'保护类路由错绑被拒：{exc}')
    else:
        raise AssertionError('保护类路由不经过该池时应拒绝')


# ---------------------------------------------------------------------------
# 旧口径：未配置 protection 的队列与历史边界样例逐值不变
# ---------------------------------------------------------------------------

LEGACY_BOUNDARY_SCENARIO = {
    'label': '同拍交割与关闭容量', 'span': 8,
    'pools': [{'key': 'p', 'slots': 1, 'windows': [{'start': 3, 'end': 5, 'slots': 0}]}],
    'classes': [
        {'key': 'active', 'label': '交互请求', 'deadline': 3, 'route': ['p']},
        {'key': 'idle', 'label': '空样本类', 'deadline': 4, 'route': ['p']},
    ],
    'requests': [
        {'key': 'arrive', 'class': 'active', 'at': 3, 'work': [1]},
        {'key': 'complete', 'class': 'active', 'at': 0, 'work': [3]},
    ],
}

LEGACY_BOUNDARY_POLICY = {
    'label': '同拍对照',
    'queues': [{'key': 'p', 'waiting': 1}],
    'retries': [
        {'key': 'active', 'limit': 1, 'timeout': 3, 'backoff': 1},
        {'key': 'idle', 'limit': 1, 'timeout': 3, 'backoff': 1},
    ],
}


def verify_legacy():
    print('\n[5] 未配置保护的旧轮次按原 FIFO 口径')
    result = run(LEGACY_BOUNDARY_SCENARIO, LEGACY_BOUNDARY_POLICY)
    states = [(r['key'], r['result'], r['ended']) for r in result['requests']]
    check(states == [('complete', 'ok', 3), ('arrive', 'ok', 6)],
          f'旧边界样例终局不变：{states}')
    samples = [(s['at'], s['slots'], s['busy'], s['waiting'])
               for s in result['samples']['p']]
    check(samples == [(0, 1, 1, 0), (3, 0, 0, 1), (5, 1, 1, 0), (6, 1, 0, 0)],
          f'旧边界样例样本轨迹不变：{samples}')
    started = [e for e in result['events'] if e['event'] == 'started']
    check(all('lane' not in e and 'quota' not in e for e in started),
          '旧口径 started 事件不携带新字段，事件形状与历史一致')
    check('reservations' not in result,
          '纯旧口径轮次结果不新增 reservations 键，结果结构与历史完全一致')
    check(result.get('reservations') is None,
          '旧池追查的保留摘要为空，前端自动隐藏保护栏')


# ---------------------------------------------------------------------------
# 真实 HTTP 入口 + 交接包复算（与 examples.walk 同一套公开接口）
# ---------------------------------------------------------------------------

def verify_http():
    print('\n[6] HTTP 入口端到端与交接包复算')
    from examples.walk import exchange, instance

    with TemporaryDirectory(prefix='ebb-reserve-') as work:
        with instance(Path(work) / 'reserve.sqlite3') as base:
            sid = exchange(base, 'scenarios', TRIPLE_SCENARIO, 201)['id']
            check(bool(sid), '录制经 POST /api/ebb/scenarios 收录')

            run_view = exchange(base, 'runs',
                                {'scenario_id': sid, 'policy': TRIPLE_POLICY}, 201)
            rid = run_view['id']
            check(all(r['result'] == 'ok' for r in run_view['requests']),
                  '保护策略经 HTTP 复演，六个请求全部成功')

            trace = exchange(base, f'runs/{rid}/pools/p')
            check(trace['reservation']['borrows_granted'] == 1
                  and trace['reservation']['protected_class'] == 'hot',
                  '池追查接口返回保留配额统计')
            check(any(e['event'] == 'started' and e.get('lane') == 'reserve-p'
                      for e in trace['events']),
                  '池事件流含 reserve-p 保护分派记录')

            archived = exchange(base, 'packets', {'run_id': rid}, 201)
            packet = exchange(base, 'packets/' + archived['id'])
            verified = exchange(base, 'verify', packet)
            check(verified['verified'] and verified['run_id'] == rid,
                  '含保护配置的交接包独立复算一致')
            restored = exchange(base, 'restore', packet, 201)
            check(restored == {'scenario_id': sid, 'run_id': rid,
                                'packet_id': archived['id']},
                  '含保护配置的交接包在同一事务恢复，引用摘要与原轮次一致')

            legacy_view = exchange(base, 'runs',
                                   {'scenario_id': sid, 'policy': LEGACY_TRIPLE_POLICY}, 201)
            check(all(r['result'] == 'ok' for r in legacy_view['requests']),
                  '同一录制用无 protection 的旧策略经 HTTP 复演成功（原口径）')

            bad = deepcopy(TRIPLE_POLICY)
            bad['queues'][0]['protection']['class'] = 'ghost'
            payload = exchange(base, 'runs', {'scenario_id': sid, 'policy': bad}, 400)
            check('未知请求类' in payload.get('error', ''),
                  f'HTTP 对错误保护配置返回 400：{payload.get("error")}')


LEGACY_TRIPLE_POLICY = {
    'label': '同录制·旧 FIFO 策略',
    'queues': [{'key': 'p', 'waiting': 8}],
    'retries': TRIPLE_POLICY['retries'],
}


def verify_bundle_file():
    print('\n[7] 粘贴用示例包 examples/reservation.json 与断言口径一致')
    bundle_path = Path(__file__).with_name('reservation.json')
    bundle = json.loads(bundle_path.read_text(encoding='utf-8'))
    check(bundle['scenario'] == TRIPLE_SCENARIO,
          'reservation.json 的 scenario 与脚本同拍三重事件录制一致')
    check(bundle['policy'] == TRIPLE_POLICY,
          'reservation.json 的 policy 与脚本保留配额策略一致')


def main():
    print('退潮 EbbGuard · 保留配额与借槽验证')
    verify_triple()
    verify_borrow_cases()
    verify_quota_capping()
    verify_protected_common_spill()
    verify_validation()
    verify_legacy()
    verify_http()
    verify_bundle_file()
    print('\n全部保留配额/借槽验证通过：同拍三重事件、短任务可借、'
          '时长与降容风险双拒、配额封顶、旧口径与交接包兼容。')


if __name__ == '__main__':
    main()
