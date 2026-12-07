"""录制缩减的单元与集成测试（仅标准库）。

运行：``python3 -m unittest discover -s tests -v``
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ebbguard.input_fields import Invalid  # noqa: E402
from ebbguard.reduction import (  # noqa: E402
    DeletionSearch,
    normalize_reduction_params,
    parse_reduction_request,
    run_reduction,
    window_after_timeout,
)
from ebbguard.scenarios import normalize_scenario  # noqa: E402
from ebbguard.workbench import Workbench  # noqa: E402

PACK_PATH = ROOT / 'examples' / 'reductions' / 'joint-contention.json'


def load_pack():
    return json.loads(PACK_PATH.read_text(encoding='utf-8'))


def job_params(pack, budget=64):
    return {'keep': pack['keep'], 'pool': pack['pool'], 'window': pack['window'],
            'min_delta': pack['min_delta'], 'budget': budget}


class WindowMetricTests(unittest.TestCase):
    def test_tail_intersection_clips_to_half_open_window(self):
        result = {'holds': [
            {'pool': 'p', 'request': 'C', 'class': 'core', 'attempt': 1, 'stage': 1,
             'start': 1, 'end': 12, 'after_timeout_ms': 6},   # 尾段 [6,12) 全在窗内
            {'pool': 'p', 'request': 'B', 'class': 'pair', 'attempt': 2, 'stage': 1,
             'start': 18, 'end': 22, 'after_timeout_ms': 4},  # 尾段 [18,22)
            {'pool': 'p', 'request': 'Z', 'class': 'x', 'attempt': 1, 'stage': 1,
             'start': 40, 'end': 50, 'after_timeout_ms': 10},  # 尾段在窗外
            {'pool': 'q', 'request': 'Q', 'class': 'x', 'attempt': 1, 'stage': 1,
             'start': 0, 'end': 9, 'after_timeout_ms': 9},    # 别的池不计
        ]}
        total, rows = window_after_timeout(result, 'p', {'start': 4, 'end': 32})
        self.assertEqual(total, 10)
        self.assertEqual([row['request'] for row in rows], ['C', 'B'])
        self.assertEqual([row['window_overlap_ms'] for row in rows], [6, 4])
        # 窗边界裁剪：尾段跨越终点时只计窗内部分
        total2, rows2 = window_after_timeout(
            result, 'p', {'start': 0, 'end': 10})
        self.assertEqual(total2, 4)  # C 尾段 [6,12) 与 [0,10) 交 4；B 尾段在 18 之后
        self.assertEqual(rows2[0]['window_overlap_ms'], 4)


class ParamValidationTests(unittest.TestCase):
    def test_default_budget_and_aliases(self):
        params = normalize_reduction_params({
            'keep': 'K', 'pool': 'p',
            'window': {'start': 1, 'end': 2}, 'min_pool_delta': 3})
        self.assertEqual(params['budget'], 256)
        self.assertEqual(params['min_delta'], 3)

    def test_bad_window_and_bounds(self):
        with self.assertRaises(Invalid):
            normalize_reduction_params({'keep': 'K', 'pool': 'p',
                                       'window': {'start': 3, 'end': 2}, 'min_delta': 0})
        with self.assertRaises(Invalid):
            normalize_reduction_params({'keep': 'K', 'pool': 'p',
                                       'window': {'start': 0, 'end': 2}, 'min_delta': -1})
        with self.assertRaises(Invalid):
            normalize_reduction_params({'keep': 'K', 'pool': 'p',
                                       'window': {'start': 0, 'end': 2}, 'min_delta': 0,
                                       'budget': 0})

    def test_unknown_keep_and_window_beyond_span(self):
        pack = load_pack()
        scenario = normalize_scenario(pack['scenario'])
        with self.assertRaises(Invalid):
            run_reduction(scenario, pack['before'], pack['after'],
                          job_params(pack) | {'keep': 'GHOST'})
        with self.assertRaises(Invalid):
            run_reduction(scenario, pack['before'], pack['after'],
                          job_params(pack) | {'window': {'start': 70, 'end': 90}})


class RequestParseTests(unittest.TestCase):
    HEX = 'a' * 64

    def test_field_aliases_and_flat_window(self):
        desc = parse_reduction_request({
            'scenario_id': self.HEX,
            'before_id': self.HEX, 'after_id': 'b' * 64,
            'target': 'K', 'resource_pool': 'p',
            'window_start': 4, 'window_end': 32,
            'min_extra': 12, 'pair_budget': 8,
        })
        self.assertEqual(desc['params']['keep'], 'K')
        self.assertEqual(desc['params']['pool'], 'p')
        self.assertEqual(desc['params']['window'], {'start': 4, 'end': 32})
        self.assertEqual(desc['params']['min_delta'], 12)
        self.assertEqual(desc['params']['budget'], 8)
        self.assertEqual(desc['before_run_id'], self.HEX)
        self.assertEqual(desc['after_run_id'], 'b' * 64)

    def test_scenario_string_is_treated_as_address(self):
        desc = parse_reduction_request({
            'scenario': self.HEX, 'before_run_id': self.HEX, 'after_run_id': 'c' * 64,
            'keep': 'K', 'pool': 'p', 'window': {'start': 0, 'end': 10}, 'min_delta': 0,
        })
        self.assertIsNone(desc['scenario'])
        self.assertEqual(desc['scenario_id'], self.HEX)

    def test_mixed_policy_modes_rejected(self):
        with self.assertRaises(Invalid):
            parse_reduction_request({
                'scenario': {'label': 'x'}, 'before': {'label': 'b'}, 'after': {'label': 'a'},
                'before_run_id': self.HEX, 'after_run_id': 'c' * 64,
                'keep': 'K', 'pool': 'p', 'window': {'start': 0, 'end': 10}, 'min_delta': 0,
            })


class JointFixtureEngineTests(unittest.TestCase):
    def setUp(self):
        self.pack = load_pack()
        self.scenario = normalize_scenario(self.pack['scenario'])

    def test_shipped_fixture_has_required_nonmonotone_landscape(self):
        report = run_reduction(self.scenario, self.pack['before'], self.pack['after'],
                               job_params(self.pack, 64))
        self.assertEqual(report['kind'], 'ebb-recording-reduction-v1')
        self.assertEqual(report['search']['status'], 'completed')
        self.assertEqual(report['search']['budget']['probes_used'], 8)
        self.assertEqual(report['minimality']['level'], 'global')
        witness = report['witness']
        self.assertEqual(witness['deleted'], ['A', 'B'])
        self.assertEqual(witness['retained'], ['C', 'K'])
        self.assertTrue(all(witness['verdict']['checks'].values()))
        labels = {'+'.join(sorted(e['deleted'])) if e['deleted'] else '': e
                  for e in report['search']['evaluations']}
        expected = self.pack['expect']['landscape']
        for label, want in expected.items():
            self.assertEqual(labels[label]['passed'], want['passed'], label)
            self.assertEqual(labels[label]['delta_ms'], want['delta_ms'], label)
        # 前置争抢 C 不可删：删 C 后候选策略下 K 成功
        self.assertFalse(labels['C']['passed'])
        self.assertEqual(labels['C']['keep_after']['result'], 'ok')
        # 单删候选各自失败，联删成立——本例的核心校验
        self.assertFalse(labels['A']['passed'])
        self.assertFalse(labels['B']['passed'])
        self.assertTrue(labels['A+B']['passed'])

    def test_budget_tiers_preserve_joint_discovery(self):
        for budget, used, deleted, level in [
            (1, 1, [], 'best_effort'),
            (2, 2, [], 'best_effort'),
            (7, 7, ['A', 'B'], 'best_effort'),
            (8, 8, ['A', 'B'], 'global'),
        ]:
            report = run_reduction(self.scenario, self.pack['before'], self.pack['after'],
                                   job_params(self.pack, budget))
            self.assertEqual(report['search']['budget']['probes_used'], used, budget)
            self.assertEqual(report['witness']['deleted'], deleted, budget)
            self.assertEqual(report['minimality']['level'], level, budget)
            if budget == 2:
                frontier = report['deletion_range']['frontier']
                self.assertTrue(any(f['deleted'] == ['A', 'B'] for f in frontier))

    def test_report_is_deterministic(self):
        a = run_reduction(self.scenario, self.pack['before'], self.pack['after'],
                          job_params(self.pack, 32))
        b = run_reduction(self.scenario, self.pack['before'], self.pack['after'],
                          job_params(self.pack, 32))
        self.assertEqual(json.dumps(a, sort_keys=True, ensure_ascii=False),
                         json.dumps(b, sort_keys=True, ensure_ascii=False))


class MockNonMonotoneSearchTests(unittest.TestCase):
    """用合成真值表验证搜索调度：所有单删失败而 {a,b} 联删成立。"""

    OPTIONAL = ['c', 'a', 'b', 'd']

    def evaluate(self, deleted):
        d = frozenset(deleted)
        if d == frozenset():
            return {'passed': True, 'delta_ms': 12}
        if d == frozenset({'a', 'b'}):
            return {'passed': True, 'delta_ms': 20}
        return {'passed': False, 'delta_ms': 0}

    def test_tight_budget_finds_joint_pair_that_greedy_misses(self):
        search = DeletionSearch(self.OPTIONAL, budget=9, min_delta=12,
                                evaluate=self.evaluate).run()
        self.assertTrue(search.truncated)
        self.assertEqual(search.used, 9)
        self.assertEqual(search.best, frozenset({'a', 'b'}))
        # 单删扫描阶段四个单删全部被查且全部不成立
        for key in self.OPTIONAL:
            self.assertIn(frozenset({key}), search.ledger)
            self.assertFalse(search.ledger[frozenset({key})]['passed'])

    def test_full_budget_proves_global_minimum(self):
        search = DeletionSearch(self.OPTIONAL, budget=64, min_delta=12,
                                evaluate=self.evaluate).run()
        self.assertFalse(search.truncated)
        self.assertEqual(len(search.ledger), 16)
        self.assertEqual(search.best, frozenset({'a', 'b'}))
        minimality = search.minimality()
        self.assertEqual(minimality['level'], 'global')
        self.assertTrue(minimality['global_checked'])


class WorkbenchIntegrationTests(unittest.TestCase):
    def test_reduce_persists_rerunnable_witness_and_supports_run_ids(self):
        pack = load_pack()
        with tempfile.TemporaryDirectory(prefix='ebb-test-') as work:
            wb = Workbench(str(Path(work) / 'test.sqlite3'))
            payload = {k: v for k, v in pack.items()
                       if k not in ('id', 'title', 'story', 'expect')}
            report = wb.reduce_recording(payload)
            self.assertEqual(report['witness']['deleted'], ['A', 'B'])
            rid = report['id']
            archived = wb.get_reduction(rid)
            self.assertEqual(archived['kind'], 'ebb-recording-reduction-v1')
            catalog = wb.catalog()
            self.assertIn(rid, [row['id'] for row in catalog['reductions']])

            before_run = wb.get_run(report['witness']['before_run_id'])
            after_run = wb.get_run(report['witness']['after_run_id'])
            k_before = next(r for r in before_run['requests'] if r['key'] == 'K')
            k_after = next(r for r in after_run['requests'] if r['key'] == 'K')
            self.assertEqual(k_before['result'], 'ok')
            self.assertNotEqual(k_after['result'], 'ok')

            # run-id 配对模式：先收录全量录制并各跑一轮，再以轮次编号缩减
            full_id = wb.admit(pack['scenario'])['id']
            rb = wb.launch({'scenario_id': full_id, 'policy': pack['before']})
            ra = wb.launch({'scenario_id': full_id, 'policy': pack['after']})
            job = {'scenario_id': full_id, 'before_run_id': rb['id'], 'after_run_id': ra['id'],
                   'keep': 'K', 'pool': 'p', 'window': pack['window'],
                   'min_delta': 12, 'budget': 64}
            report2 = wb.reduce_recording(job)
            self.assertEqual(report2['witness']['deleted'], ['A', 'B'])
            self.assertEqual(report2['minimality']['level'], 'global')


if __name__ == '__main__':
    unittest.main(verbosity=2)
