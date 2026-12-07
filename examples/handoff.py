"""值守分配验收：两小组各一份名额，交叠片段与片外后台尝试。

场景：x 是一条两段链路，在入口池 pa 排队并占槽后，又在依赖池 pb 排队并占槽；
y 只走 pb；z 在片段右边界之后才占 pb。前轮全部成功，后轮 x、y 回退。
报告需把 x 分给任一轮在片段内有触点的置顶小组 a，把 y 分给依赖主窗 b，
同数覆盖时也不能把 y 挤给 a；再用片段 c 的单片段口径核对合并总量。
"""
from ebbguard.assignments import distribute
from ebbguard.scenarios import normalize_scenario
from ebbguard.runs import run_record
from ebbguard.workbench import Workbench

SCENARIO = {
    'label': '交接验收 · 交叠片段与片外后台', 'span': 40,
    'pools': [{'key': 'pa', 'slots': 1, 'windows': []},
              {'key': 'pb', 'slots': 1, 'windows': []}],
    'classes': [{'key': 'both', 'label': '两段链路', 'deadline': 20, 'route': ['pa', 'pb']},
                {'key': 'only', 'label': '依赖单元', 'deadline': 20, 'route': ['pb']},
                {'key': 'late', 'label': '片外后台', 'deadline': 20, 'route': ['pb']}],
    'requests': [{'key': 'x', 'class': 'both', 'at': 0, 'work': [2, 13]},
                 {'key': 'y', 'class': 'only', 'at': 0, 'work': [3]},
                 {'key': 'z', 'class': 'late', 'at': 30, 'work': [5]}],
}
BEFORE = {'label': '前 · 宽期限',
          'queues': [{'key': 'pa', 'waiting': 4}, {'key': 'pb', 'waiting': 4}],
          'retries': [{'key': 'both', 'limit': 1, 'timeout': 20, 'backoff': 1},
                      {'key': 'only', 'limit': 1, 'timeout': 10, 'backoff': 1},
                      {'key': 'late', 'limit': 1, 'timeout': 2, 'backoff': 1}]}
AFTER = {'label': '后 · 收紧期限',
         'queues': [{'key': 'pa', 'waiting': 4}, {'key': 'pb', 'waiting': 4}],
         'retries': [{'key': 'both', 'limit': 1, 'timeout': 6, 'backoff': 1},
                     {'key': 'only', 'limit': 1, 'timeout': 1, 'backoff': 1},
                     {'key': 'late', 'limit': 1, 'timeout': 2, 'backoff': 1}]}
# 小组 a 置顶、一个名额；小组 b 一个名额；小组 c 零名额。a 与 b 的时间窗交叠。
SEGMENTS = [
    {'key': 'a', 'label': '置顶 · 入口窗口', 'start': 1, 'end': 3, 'pool': 'pa', 'capacity': 1, 'pinned': True},
    {'key': 'b', 'label': '依赖主窗', 'start': 2, 'end': 13, 'pool': 'pb', 'capacity': 1, 'pinned': False},
    {'key': 'c', 'label': '依赖尾窗', 'start': 9, 'end': 13, 'pool': 'pb', 'capacity': 0, 'pinned': False},
]


def pinned_tie_check():
    """同等覆盖时置顶小组多接：四个回退请求，置顶两席、非置顶三席。"""
    recorded = normalize_scenario({
        'label': '置顶优先', 'span': 10,
        'pools': [{'key': 'pb', 'slots': 1, 'windows': []}],
        'classes': [{'key': 'only', 'label': '依赖单元', 'deadline': 10, 'route': ['pb']}],
        'requests': [{'key': 'x', 'class': 'only', 'at': 0, 'work': [1]},
                     {'key': 'y', 'class': 'only', 'at': 0, 'work': [1]},
                     {'key': 'z', 'class': 'only', 'at': 0, 'work': [1]},
                     {'key': 'w', 'class': 'only', 'at': 0, 'work': [1]}],
    })
    before = run_record(recorded, {'label': '前',
                                   'queues': [{'key': 'pb', 'waiting': 4}],
                                   'retries': [{'key': 'only', 'limit': 1, 'timeout': 10, 'backoff': 1}]})
    after = run_record(recorded, {'label': '后',
                                  'queues': [{'key': 'pb', 'waiting': 4}],
                                  'retries': [{'key': 'only', 'limit': 1, 'timeout': 1, 'backoff': 1}]})
    assert after['result']['counts'] == {'only': {'ok': 1, 'attempt_timeout': 3}}
    segments = [
        {'key': 'pinned', 'label': '置顶两席', 'start': 0, 'end': 2, 'pool': 'pb',
         'capacity': 2, 'pinned': True},
        {'key': 'spare', 'label': '普通三席', 'start': 0, 'end': 3, 'pool': 'pb',
         'capacity': 3, 'pinned': False},
    ]
    result = distribute(before, after, recorded, segments)
    rows = {row['key']: row for row in result['requests']}
    # 置顶两席与普通三席同窗，任何三请求组合都能全覆盖；此时置顶组应尽量接满两席，
    # 而不是把覆盖量交给非置顶组。w 在后轮仍成功，故不计入回退请求。
    assert result['summary'] == {'regressions': 3, 'assigned': 3, 'no_contact': 0,
                                 'capacity_full': 0, 'pinned_assigned': 2}
    assert sorted(rows[key]['segment'] for key in rows) == ['pinned', 'pinned', 'spare']
    assert [rows[key]['reason'] for key in ('x', 'y', 'z')] == ['assigned', 'assigned', 'assigned']


def scenario():
    return normalize_scenario(SCENARIO)


def acceptance_check():
    recorded = scenario()
    before = run_record(recorded, BEFORE)
    after = run_record(recorded, AFTER)
    result = distribute(before, after, recorded, SEGMENTS)
    rows = {row['key']: row for row in result['requests']}
    segments = {row['key']: row for row in result['segments']}

    assert before['result']['counts'] == {'both': {'ok': 1}, 'only': {'ok': 1},
                                        'late': {'attempt_timeout': 1}}
    assert after['result']['counts'] == {'both': {'attempt_timeout': 1},
                                        'only': {'attempt_timeout': 1}, 'late': {'attempt_timeout': 1}}
    # x 两轮都在 a、b 片段内排过队或占过槽；y 只在 b 有触点；z 的占槽落在片段右侧之后。
    assert rows['x']['eligible_segments'] == ['a', 'b', 'c']
    assert rows['y']['eligible_segments'] == ['b']
    assert result['summary'] == {'regressions': 2, 'assigned': 2, 'no_contact': 0,
                                 'capacity_full': 0, 'pinned_assigned': 1}
    assert rows['x']['segment'] == 'a' and segments['a']['covered'] == ['x']
    assert rows['y']['segment'] == 'b' and segments['b']['covered'] == ['y']
    assert segments['b']['eligible'] == 2

    # 每个片段分别计超时后槽位毫秒；后轮 y 的 3 ms 工作已终结，超时后仅 2 ms。
    assert segments['a']['after_timeout_ms'] == 0
    assert segments['b']['after_timeout_ms'] == 8
    assert segments['c']['after_timeout_ms'] == 4
    assert segments['b']['after_timeout_ms_by_run'] == {'before': 0, 'after': 8}

    # b 与 c 交叠 [9,13)：x 在 pb 的后台占槽 [3,16) 超时后 10 ms，c 口径 4 ms；
    # b 单口径 8 ms 已包含该 4 ms，所以 b∪c 合并只算 8 ms，不是 12。
    assert result['merged']['after_timeout_ms'] == 8
    assert result['merged']['after_timeout_ms_by_run'] == {'before': 0, 'after': 8}
    assert result['merged']['window_ms_by_pool'] == {'pa': 2, 'pb': 11}
    assert segments['b']['after_timeout_ms'] + segments['c']['after_timeout_ms'] == 12

    # 只剩 c 时：x 仍能在 c 内找到触点，但零名额判为小组容量不足；
    # y 的 0–3 ms 占槽完全在窗口前，判为没有触点，并仍附可追查的池与时间。
    narrow = distribute(before, after, recorded, [SEGMENTS[2]])
    narrow_rows = {row['key']: row for row in narrow['requests']}
    assert narrow['summary'] == {'regressions': 2, 'assigned': 0, 'no_contact': 1,
                                 'capacity_full': 1, 'pinned_assigned': 0}
    assert narrow_rows['x']['reason'] == 'capacity_full' and narrow_rows['x']['eligible_segments'] == ['c']
    assert narrow_rows['y']['reason'] == 'no_contact' and narrow_rows['y']['eligible_segments'] == []
    assert narrow_rows['y']['touchpoints']['pools'] == ['pb']
    assert [row['start'] for row in narrow_rows['y']['touchpoints']['slots']] == [0, 0]
    assert narrow['merged']['after_timeout_ms'] == 4

    # z 从未成为回退请求，且它的物理占槽在 [30,35) 之后，不入任何片段数字。
    assert 'z' not in rows
    assert all(row['start'] < 13 for row in result['requests'][0]['contacts'][0]['slots'])


def workbench_check():
    from pathlib import Path
    import tempfile
    from threading import Thread
    from urllib.request import urlopen

    from ebbguard.httpd import Handler, server
    from examples.walk import exchange

    class Quiet(Handler):
        def log_message(self, format, *args):
            return

    with tempfile.TemporaryDirectory(prefix='ebb-assign-') as work:
        app = Workbench(Path(work) / 'assign.sqlite3')
        admitted = app.admit(SCENARIO)
        before = app.launch({'scenario_id': admitted['id'], 'policy': BEFORE})
        after = app.launch({'scenario_id': admitted['id'], 'policy': AFTER})
        result = app.distribute({'before': before['id'], 'after': after['id'], 'segments': SEGMENTS})
        assert result['summary']['assigned'] == 2
        other = app.admit(dict(SCENARIO, label='另一份录制'))
        crossed = app.launch({'scenario_id': other['id'], 'policy': BEFORE})
        try:
            app.distribute({'before': before['id'], 'after': crossed['id'], 'segments': SEGMENTS})
        except ValueError as exc:
            assert '同一份录制' in str(exc)
        else:
            raise AssertionError('异源轮次应拒绝值守分配')

        bad = dict(SEGMENTS[0], pool='missing')
        try:
            app.distribute({'before': before['id'], 'after': after['id'], 'segments': [bad]})
        except ValueError as exc:
            assert '未知资源池' in str(exc)
        else:
            raise AssertionError('未知资源池应拒绝值守分配')

        duplicate = [SEGMENTS[0], dict(SEGMENTS[1], key='a')]
        try:
            app.distribute({'before': before['id'], 'after': after['id'], 'segments': duplicate})
        except ValueError as exc:
            assert '编号重复' in str(exc)
        else:
            raise AssertionError('重复片段编号应拒绝值守分配')

    # 公开入口也走同一套裁决，异源与坏片段以 400 返回。
    with tempfile.TemporaryDirectory(prefix='ebb-assign-http-') as work:
        with server('127.0.0.1', 0, Path(work) / 'assign.sqlite3', handler=Quiet) as live:
            worker = Thread(target=live.serve_forever, daemon=True)
            worker.start()
            base = f'http://127.0.0.1:{live.server_port}'
            sid = exchange(base, 'scenarios', SCENARIO, 201)['id']
            before_http = exchange(base, 'runs', {'scenario_id': sid, 'policy': BEFORE}, 201)['id']
            after_http = exchange(base, 'runs', {'scenario_id': sid, 'policy': AFTER}, 201)['id']
            got = exchange(base, 'assignments',
                           {'before': before_http, 'after': after_http, 'segments': SEGMENTS})
            assert got['summary']['assigned'] == 2 and got['merged']['after_timeout_ms'] == 8
            exchange(base, 'assignments', {'before': before_http, 'after': after_http,
                                           'segments': [dict(SEGMENTS[0], pool='nope')]}, 400)
            exchange(base, 'assignments', {'before': before_http, 'after': after_http,
                                           'segments': [dict(SEGMENTS[0], capacity=True)]}, 400)
            page = urlopen(base, timeout=6).read().decode()
            assert '把回退请求分给值守小组' in page
            live.shutdown()
            worker.join(timeout=5)


if __name__ == '__main__':
    acceptance_check()
    pinned_tie_check()
    workbench_check()
    print('值守分配 · 两小组各一名额，x 由置顶小组接、y 只入依赖窗，片段交叠加后台片外尝试的总量核对一致')
