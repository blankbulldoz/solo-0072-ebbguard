"""共享重试额度的两组验收演示。

第一组「两类三批」：两个持续类跨四个补给批次，含短期限请求在补给同拍过期
（不占额度）、持续在队的类与较晚加入的类，比较授予次序与两类及时结果。

第二组「交接策略」：普通补传、持续遥测、较晚就绪的告警三类，每拍补 2 个、
共 6 拍。对比 fair_round_robin 与 alert_leftover_first 两种口径，输出三类
实际授予时刻、期限内成功数，以及规则冲突时明确先保哪一项。

直接运行：python3 -m examples.handoff
"""
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from .walk import instance, exchange


# --------------------------------------------------------------------------
# 场景一：两类（持续类 alpha、晚到类 beta）+ 短期限类 sigma，跨四个补给批次
# --------------------------------------------------------------------------

def scenario_one():
    scenario = {
        'label': '共享额度 · 两类三批验收', 'span': 60,
        'pools': [{'key': 'gate', 'slots': 4,
                   'windows': [{'start': 0, 'end': 13, 'slots': 0}]}],
        'classes': [
            {'key': 'alpha', 'label': '持续类', 'deadline': 45, 'route': ['gate']},
            {'key': 'sigma', 'label': '短期限类', 'deadline': 6, 'route': ['gate']},
            {'key': 'beta', 'label': '晚到类', 'deadline': 40, 'route': ['gate']}],
        'requests': [
            {'key': 'a1', 'class': 'alpha', 'at': 0, 'work': [2]},
            {'key': 'a2', 'class': 'alpha', 'at': 0, 'work': [2]},
            {'key': 'a3', 'class': 'alpha', 'at': 0, 'work': [2]},
            # 短期限：t=5 退避结束入闸门，t=6 首个补给同拍到调用方期限，失效且不占额度
            {'key': 'short', 'class': 'sigma', 'at': 0, 'work': [2]},
            # 晚到：t=10 到达，t=13 退避结束，t=18 首次参与补给仲裁
            {'key': 'late', 'class': 'beta', 'at': 10, 'work': [2]}],
    }
    policy = {
        'label': '共享额度 · 两类', 'queues': [{'key': 'gate', 'waiting': 8}],
        'retries': [{'key': 'alpha', 'limit': 4, 'timeout': 2, 'backoff': 3},
                    {'key': 'sigma', 'limit': 4, 'timeout': 2, 'backoff': 3},
                    {'key': 'beta', 'limit': 4, 'timeout': 2, 'backoff': 3}],
        'quota': {'pool': 'gate', 'amount': 2, 'period_ms': 6, 'ticks': 4, 'max_balance': 4,
                  'max_wait_ms': 30, 'policy': 'fair_round_robin',
                  'alert_classes': [], 'initial': 0}}
    return scenario, policy


# --------------------------------------------------------------------------
# 场景二：三类六拍交接策略
# --------------------------------------------------------------------------

def scenario_two():
    # 池在 t=26 恢复，决策拍 t=24 授予的尝试可在期限内成功。
    # 主体三类：backfill 普通补传、telemetry 持续遥测、alert 告警（alNow/alLate 两个子类，
    # 对应两种到期时刻）。filler 是早期低需求的辅助类，只用于把余量结转到决策拍。
    scenario = {
        'label': '共享额度 · 三类六拍交接', 'span': 90,
        'pools': [{'key': 'gate', 'slots': 8,
                   'windows': [{'start': 0, 'end': 26, 'slots': 0}]}],
        'classes': [
            {'key': 'backfill', 'label': '普通补传', 'deadline': 80, 'route': ['gate']},
            {'key': 'telemetry', 'label': '持续遥测', 'deadline': 80, 'route': ['gate']},
            {'key': 'filler', 'label': '早期低需求辅助', 'deadline': 14, 'route': ['gate']},
            {'key': 'alNow', 'label': '本拍到期告警', 'deadline': 6, 'route': ['gate']},
            {'key': 'alLate', 'label': '下拍前到期告警', 'deadline': 14, 'route': ['gate']}],
        'requests': [
            # 早期低需求辅助：t=6 授予一次后即终局（limit=2），把余量结转到决策拍
            {'key': 'hold', 'class': 'filler', 'at': 0, 'work': [2]},
            # 持续遥测代表（第一轮），t=20 入闸门
            {'key': 'tm1', 'class': 'telemetry', 'at': 16, 'work': [2]},     # E20
            # backfill 代表 E20（第一轮）与紧急第二申请 E22（等待保证 30，进 leftover）
            {'key': 'bfRep', 'class': 'backfill', 'at': 16, 'work': [2]},    # E20
            {'key': 'bfU', 'class': 'backfill', 'at': 18, 'work': [2]},      # E22 wait→30
            # alNow：恰在决策拍 t=24 同拍到期，失效且不占额度
            {'key': 'alNow1', 'class': 'alNow', 'at': 18, 'work': [2]},      # E22 dl24
            # alLate 代表 E20（第一轮）与临期第二申请 E22（下拍前到期，进 leftover）
            {'key': 'alRep', 'class': 'alLate', 'at': 16, 'work': [2]},      # E20 dl30
            {'key': 'alU', 'class': 'alLate', 'at': 18, 'work': [2]}],       # E22 dl32
    }
    base = {
        'label': '交接策略', 'queues': [{'key': 'gate', 'waiting': 40}],
        'retries': [
            {'key': 'backfill', 'limit': 5, 'timeout': 2, 'backoff': 2},
            {'key': 'telemetry', 'limit': 5, 'timeout': 2, 'backoff': 2},
            {'key': 'filler', 'limit': 2, 'timeout': 2, 'backoff': 2},
            {'key': 'alNow', 'limit': 5, 'timeout': 2, 'backoff': 2},
            {'key': 'alLate', 'limit': 5, 'timeout': 2, 'backoff': 2}],
        # max_wait=8：E22 的第二申请在 t=24 判定为「下一拍前失效」的紧急申请，
        # 与同类代表一起制造 leftover 二选一。max_balance=4 使第一轮后恰好剩 1 席。
        'quota': {'pool': 'gate', 'amount': 2, 'period_ms': 6, 'ticks': 6, 'max_balance': 4,
                  'max_wait_ms': 8, 'alert_classes': ['alNow', 'alLate'], 'initial': 0}}
    fair = deepcopy(base)
    fair['label'] = '交接 · 公平轮询'
    fair['quota']['policy'] = 'fair_round_robin'
    alert = deepcopy(base)
    alert['label'] = '交接 · 告警优先'
    alert['quota']['policy'] = 'alert_leftover_first'
    return scenario, fair, alert


# --------------------------------------------------------------------------
# 报告与断言
# --------------------------------------------------------------------------

def _events(run):
    return run['events'] if 'events' in run else run['result']['events']


def _quota(run, pool='gate'):
    quota = run['quota'] if 'quota' in run else run['result']['quota']
    return quota[pool]


def _requests(run):
    return run['requests'] if 'requests' in run else run['result']['requests']


def grant_moments(run):
    """返回 类 -> [授予时刻]，以及 类 -> 期限内成功数。"""
    grant_at = {}
    for event in _events(run):
        if event['event'] == 'quota_granted':
            grant_at.setdefault(event['kind'], []).append(event['at'])
    success = Counter()
    for request in _requests(run):
        if request['result'] == 'ok':
            success[request['class']] += 1
    return grant_at, success


def print_ledger(run, pool='gate'):
    for row in _quota(run, pool)['ledger']:
        print(f"  拍 {row['at']:>2} ms  余量 {row['balance_before']}→{row['balance_after']}")
        if row['granted']:
            print('      授予 ' + '，'.join(f'{req}({kind}/{rule})' for req, kind, rule in row['granted']))
        if row['expired']:
            print('      失效 ' + '，'.join(f'{req}({kind}/{reason})' for req, kind, reason in row['expired']))
        for note in row['conflicts']:
            print('      冲突 ' + note)


def verify_one(base):
    scenario, policy = scenario_one()
    address = exchange(base, 'scenarios', scenario, 201)['id']
    run = exchange(base, 'runs', {'scenario_id': address, 'policy': policy}, 201)
    print('【场景一 · 两类三批】')
    print_ledger(run)
    ledger = _quota(run)['ledger']
    # 短期限请求在首个补给同拍过期且不占额度
    first = ledger[0]
    assert first['at'] == 6
    assert any(req == 'short' for req, _, reason in first['expired']
               if reason == 'caller_deadline'), 'short 须在 t=6 同拍过期'
    assert not any(req == 'short' for req, _, _ in first['granted']), 'short 过期不得占额度'
    # 晚到类在 t=18 才首次获得授予
    late_grants = [row['at'] for row in ledger
                   if any(req == 'late' for req, _, _ in row['granted'])]
    assert late_grants and late_grants[0] == 18, 'late 须在 t=18 首次获授'
    # 持续类 alpha 与晚到类 beta 都拿到授予，且 alpha 跨多拍持续获得
    alpha_ticks = [row['at'] for row in ledger
                   if any(kind == 'alpha' for _, kind, _ in row['granted'])]
    assert len(alpha_ticks) >= 3, '持续类 alpha 须跨至少三拍获得机会'
    grant_at, success = grant_moments(run)
    print('  各类授予时刻：', {k: v for k, v in grant_at.items()})
    print('  期限内成功数：', dict(success))
    print('  结论：短期限同拍过期不占额度；持续类跨拍获授、晚到类在 t=18 加入。\n')
    return run


def verify_two(base):
    scenario, fair, alert = scenario_two()
    address = exchange(base, 'scenarios', scenario, 201)['id']
    runs = {}
    for name, policy in (('公平轮询', fair), ('告警优先', alert)):
        runs[name] = exchange(base, 'runs', {'scenario_id': address, 'policy': policy}, 201)

    print('【场景二 · 三类六拍交接策略】')
    summary = {}
    for name, run in runs.items():
        print(f'—— 口径：{name} ——')
        print_ledger(run)
        grant_at, success = grant_moments(run)
        summary[name] = (grant_at, success)
        print('  各类授予时刻：', {k: v for k, v in grant_at.items()})
        print('  期限内成功数：', dict(success))
        # 持续在队的类：相邻两次授予间隔不超过三个补给节拍（3 × period = 18ms）
        for kind in ('backfill', 'telemetry'):
            moments = sorted(grant_at.get(kind, []))
            if len(moments) >= 2:
                gaps = [b - a for a, b in zip(moments, moments[1:])]
                assert all(gap <= 18 for gap in gaps), f'{kind} 相邻授予间隔超过三拍'
        print()

    decision = {}
    for name, run in runs.items():
        tick24 = next(row for row in _quota(run)['ledger'] if row['at'] == 24)
        decision[name] = tick24
        # alNow 必须在决策拍同拍过期且不占额度
        assert any(req == 'alNow1' and reason == 'caller_deadline'
                   for req, _, reason in tick24['expired']), 'alNow1 须在 t=24 同拍过期'
        assert not any(req == 'alNow1' for req, _, _ in tick24['granted']), 'alNow1 不得占额度'
        assert tick24['conflicts'], '决策拍须记录规则冲突及先保哪一项'

    # 两口径在唯一剩余席位上的取舍必须不同：bfU 与 alU 二选一。
    fair_winner = {req for req, _, _ in decision['公平轮询']['granted']}
    alert_winner = {req for req, _, _ in decision['告警优先']['granted']}
    assert 'bfU' in fair_winner and 'alU' not in fair_winner, '公平口径应先保普通类等待保证 bfU'
    assert 'alU' in alert_winner and 'bfU' not in alert_winner, '告警优先应先保临期告警 alU'
    print('  冲突拍 t=24 唯一剩余席位取舍：')
    print('    · 公平轮询授予 bfU（普通类等待保证），alU 落空并在下拍前失效；')
    print('    · 告警优先授予 alU（临期告警剩余机会），bfU 落空并触及等待保证失效。')
    print('  规则冲突留痕已生成，两口径授予与落空结果明确可区分。')
    print('  上线口径选择：')
    print('    · 公平轮询：规则冲突时先保普通类等待保证，临期告警让位；')
    print('    · 告警优先：规则冲突时先保临期告警剩余机会，普通类等待保证让位。')
    return runs


@contextmanager
def temp_base():
    with TemporaryDirectory(prefix='ebb-handoff-') as work:
        with instance(Path(work) / 'handoff.sqlite3') as base:
            yield base


def main():
    with temp_base() as base:
        verify_one(base)
        verify_two(base)
        print('共享额度两组验收全部通过。')


if __name__ == '__main__':
    main()
