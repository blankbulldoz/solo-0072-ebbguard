"""采样桶复核演练：最小记录、交叠窗口与降容、计数冲突、探索预算，运行后清理临时目录。"""
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.walk import exchange, instance


def minimal_order():
    return {
        'label': '最小记录 · 快慢先后', 'span': 2,
        'pools': [{'key': 'p', 'slots': 1, 'windows': []}],
        'classes': [
            {'key': 'fast', 'label': '快请求', 'deadline': 1, 'route': ['p'], 'work': [1]},
            {'key': 'slow', 'label': '慢请求', 'deadline': 10, 'route': ['p'], 'work': [3]}],
        'buckets': [{'start': 0, 'end': 2, 'counts': {'fast': 1, 'slow': 1}}],
        'per_ms': 1,
        'policy': {'label': '候选 · 单槽先到先得', 'queues': [{'key': 'p', 'waiting': 4}],
                   'retries': [{'key': 'fast', 'limit': 1, 'timeout': 5, 'backoff': 1},
                               {'key': 'slow', 'limit': 1, 'timeout': 5, 'backoff': 1}]},
        'limits': {'timely': [{'key': 'fast', 'min_bps': 10000}, {'key': 'slow', 'min_bps': 0}],
                   'max_after_timeout_ms': 0},
        'budget': 256}


def overlap_order(reduced):
    return {
        'label': '交叠窗口' + (' · 一次降容' if reduced else ''), 'span': 3,
        'pools': [{'key': 'p', 'slots': 1,
                   'windows': [{'start': 2, 'end': 3, 'slots': 0}] if reduced else []}],
        'classes': [
            {'key': 'fast', 'label': '快请求', 'deadline': 2, 'route': ['p'], 'work': [1]},
            {'key': 'slow', 'label': '慢请求', 'deadline': 10, 'route': ['p'], 'work': [2]}],
        'buckets': [{'start': 0, 'end': 2, 'counts': {'fast': 1, 'slow': 1}},
                    {'start': 1, 'end': 3, 'counts': {'fast': 1, 'slow': 1}}],
        'per_ms': 1,
        'policy': {'label': '候选 · 单槽先到先得', 'queues': [{'key': 'p', 'waiting': 4}],
                   'retries': [{'key': 'fast', 'limit': 1, 'timeout': 5, 'backoff': 1},
                               {'key': 'slow', 'limit': 1, 'timeout': 5, 'backoff': 1}]},
        'limits': {'timely': [{'key': 'fast', 'min_bps': 10000}, {'key': 'slow', 'min_bps': 0}],
                   'max_after_timeout_ms': 0},
        'budget': 256}


def budget_order():
    return {
        'label': '探索预算 · 宽窗稀疏计数', 'span': 4,
        'pools': [{'key': 'p', 'slots': 1, 'windows': []}],
        'classes': [
            {'key': 'fast', 'label': '快请求', 'deadline': 10, 'route': ['p'], 'work': [1]},
            {'key': 'slow', 'label': '慢请求', 'deadline': 10, 'route': ['p'], 'work': [1]}],
        'buckets': [{'start': 0, 'end': 4, 'counts': {'fast': 1, 'slow': 1}}],
        'per_ms': 1,
        'policy': {'label': '候选 · 单槽先到先得', 'queues': [{'key': 'p', 'waiting': 4}],
                   'retries': [{'key': 'fast', 'limit': 1, 'timeout': 5, 'backoff': 1},
                               {'key': 'slow', 'limit': 1, 'timeout': 5, 'backoff': 1}]},
        'limits': {'timely': [{'key': 'fast', 'min_bps': 10000}, {'key': 'slow', 'min_bps': 10000}],
                   'max_after_timeout_ms': 0},
        'budget': 2}


def replay_witness(base, order, verdict, status):
    """把复核给出的明细经公开入口重放，核对编号、轮次与门槛一致。"""
    witness = verdict['witnesses'][status]
    scenario = exchange(base, 'scenarios', witness['scenario'], 201)
    assert scenario['id'] == witness['scenario_id']
    run = exchange(base, 'runs', {'scenario_id': scenario['id'], 'policy': order['policy']}, 201)
    assert run['id'] == witness['run_id']
    gate = exchange(base, 'gates', {'run_id': run['id'], 'limits': order['limits']})
    assert gate == witness['gate'] and gate['status'] == status
    return run


def main():
    with TemporaryDirectory(prefix='ebb-buckets-') as work:
        with instance(Path(work) / 'review.sqlite3') as base:
            order = minimal_order()
            verdict = exchange(base, 'reviews', order, 201)
            assert verdict['verdict'] == 'mixed' and (verdict['total'], verdict['explored']) == (2, 2)
            assert verdict['order']['buckets'] == order['buckets']
            assert exchange(base, 'reviews', order, 201)['id'] == verdict['id']
            placement = {s: [(r['class'], r['at']) for r in verdict['witnesses'][s]['scenario']['requests']]
                         for s in ('pass', 'fail')}
            assert placement['pass'] == [('fast', 0), ('slow', 1)]
            assert placement['fail'] == [('slow', 0), ('fast', 1)]
            runs = {s: replay_witness(base, order, verdict, s) for s in ('pass', 'fail')}
            minimal_fail_run = runs['fail']['id']
            fast = {s: next(r for r in run['requests'] if r['class'] == 'fast')
                    for s, run in runs.items()}
            assert fast['pass']['result'] == 'ok' and fast['fail']['result'] == 'deadline'
            review_id = verdict['id']
            print('最小记录 · 两种先后均符合桶计数，快请求达标相反，正反明细经公开入口重放一致')

            verdict = exchange(base, 'reviews', overlap_order(False), 201)
            assert verdict['verdict'] == 'pass' and verdict['exhausted']
            assert (verdict['total'], verdict['explored']) == (2, 2)
            print('交叠窗口 · 各窗单独合法且交叠处只能由同类错开占位，两种解释均通过，确定可发')

            reduced = overlap_order(True)
            verdict = exchange(base, 'reviews', reduced, 201)
            assert verdict['verdict'] == 'mixed' and verdict['total'] == 2
            runs = {s: replay_witness(base, reduced, verdict, s) for s in ('pass', 'fail')}
            fast = {s: next(r for r in run['requests'] if r['class'] == 'fast')
                    for s, run in runs.items()}
            assert fast['pass']['result'] == 'ok' and fast['fail']['result'] == 'deadline'
            print('一次降容 · 同一记录加入 [2,3) 零槽后结论变为正反并存，可发结论被推翻')

            conflict = dict(order, label='同毫秒上限冲突',
                            buckets=[{'start': 0, 'end': 2, 'counts': {'fast': 3}}])
            verdict = exchange(base, 'reviews', conflict, 201)
            assert verdict['verdict'] == 'conflict' and verdict['total'] == 0
            assert any('超过' in row for row in verdict['conflicts'])
            joint = dict(order, label='交叠计数冲突',
                         buckets=[{'start': 0, 'end': 2, 'counts': {'fast': 1, 'slow': 1}},
                                  {'start': 0, 'end': 2, 'counts': {'fast': 2}}])
            verdict = exchange(base, 'reviews', joint, 201)
            assert verdict['verdict'] == 'conflict'
            assert any('矛盾' in row for row in verdict['conflicts'])
            coupled = dict(order, label='耦合安置冲突', span=3,
                           buckets=[{'start': 0, 'end': 2, 'counts': {'fast': 1, 'slow': 1}},
                                    {'start': 1, 'end': 3, 'counts': {'fast': 1, 'slow': 1}},
                                    {'start': 0, 'end': 3, 'counts': {'fast': 1, 'slow': 1}}])
            verdict = exchange(base, 'reviews', coupled, 201)
            assert verdict['verdict'] == 'conflict'
            assert any('无法同时安置' in row for row in verdict['conflicts'])
            print('计数冲突 · 单窗超限、单类矛盾与耦合安置失败均被指出')

            verdict = exchange(base, 'reviews', budget_order(), 201)
            assert verdict['verdict'] == 'unknown' and not verdict['exhausted']
            assert (verdict['explored'], verdict['total']) == (2, 12)
            print('探索预算 · 12 条可行明细只复演 2 条且均通过，其余 10 条标记未查清')

            bad = dict(order, buckets=[{'start': 0, 'end': 2, 'counts': {'fast': 1, 'ghost': 1}}])
            exchange(base, 'reviews', bad, 400)
            exchange(base, 'reviews', dict(order, budget=0), 400)
            exchange(base, 'reviews', dict(order, buckets=[{'start': 0, 'end': 2, 'counts': {'fast': 0}}]), 400)
            exchange(base, 'reviews', dict(order, buckets=[{'start': 0, 'end': 3, 'counts': {'fast': 1}}]), 400)
            print('输入校验 · 未知类、零预算、全零计数与越界窗均获拒')

            kept = exchange(base, f'reviews/{review_id}')
            assert kept['verdict'] == 'mixed'
            assert kept['witnesses']['fail']['run_id'] == minimal_fail_run
            exchange(base, f'reviews/{"0" * 64}', status=404)
            catalog = exchange(base, 'catalog')
            assert any(row['id'] == review_id for row in catalog['reviews'])
            print('复核存档 · 结论可再取且目录列出复核单，未知编号获拒')


if __name__ == '__main__':
    main()
