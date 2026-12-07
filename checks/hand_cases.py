"""手算反例。

每个用例都是一条只含公开输入的小录制与策略；末尾的 EXPECT 由人工按
PROJECT_SPEC.md 逐拍推导，不取自任何一次产品复演。检查时独立模型与产品
复演都必须逐项吻合这些常量，因此它们同时充当公开预期与实现对照。

反例规模都很小，槽位时间可以纸笔复算：

H1 完成与请求期限同拍：完成先交割，请求以 ok 结束。
H2 完成与单次尝试期限同拍：完成先交割，ok 胜过超时。
H3 尝试先超时而后台阶段继续：超时后槽位仍被占，后续请求只能等到阶段结束。
H4 队列中到期的尝试必须撤下：它不得再占槽，后续请求因此拿到槽。
H5 降容到零的同拍完成旧阶段但不得分派新阶段；容量恢复拍才开新阶段。
H6 退避恰好落在逻辑期限：不再开启新尝试，终局停在首次尝试结果。
H7 半开降容窗与同拍到达：降容拍之后到达的新请求受新容量限制。
"""

CASES = {
    'same_tick_complete_beats_request_deadline': {
        'scenario': {
            'label': '同拍执行-请求期限', 'span': 8,
            'pools': [{'key': 'p', 'slots': 1, 'windows': []}],
            'classes': [{'key': 'c', 'label': '类', 'deadline': 3, 'route': ['p']}],
            'requests': [{'key': 'a', 'class': 'c', 'at': 0, 'work': [3]}]},
        'policy': {
            'label': '单尝试', 'queues': [{'key': 'p', 'waiting': 0}],
            'retries': [{'key': 'c', 'limit': 1, 'timeout': 3, 'backoff': 1}]},
        'expect': {
            'requests': [('a', 'ok', 3)],
            'holds': [('p', 'a', 1, 1, 0, 3, 0)],
            'samples': {'p': [(0, 1, 1, 0), (3, 1, 0, 0)]},
            'events': [('capacity', 0, {'pool': 'p', 'slots': 1, 'busy': 0}),
                       ('arrival', 0, {'request': 'a'}),
                       ('attempt', 0, {'request': 'a', 'attempt': 1, 'stage': 1}),
                       ('queued', 0, {'request': 'a', 'attempt': 1, 'stage': 1, 'pool': 'p'}),
                       ('started', 0, {'request': 'a', 'attempt': 1, 'stage': 1,
                                       'pool': 'p', 'finish': 3}),
                       ('completed_stage', 3, {'request': 'a', 'attempt': 1, 'stage': 1,
                                               'pool': 'p', 'detached': False}),
                       ('attempt_ended', 3, {'request': 'a', 'attempt': 1, 'stage': 1,
                                             'result': 'ok'}),
                       ('request_ended', 3, {'request': 'a', 'result': 'ok'})]}},

    'same_tick_complete_beats_attempt_timeout': {
        'scenario': {
            'label': '同拍执行-尝试期限', 'span': 8,
            'pools': [{'key': 'p', 'slots': 1, 'windows': []}],
            'classes': [{'key': 'c', 'label': '类', 'deadline': 6, 'route': ['p']}],
            'requests': [{'key': 'b', 'class': 'c', 'at': 0, 'work': [3]}]},
        'policy': {
            'label': '允许重试', 'queues': [{'key': 'p', 'waiting': 0}],
            'retries': [{'key': 'c', 'limit': 2, 'timeout': 3, 'backoff': 1}]},
        'expect': {
            'requests': [('b', 'ok', 3)],
            'holds': [('p', 'b', 1, 1, 0, 3, 0)],
            'samples': {'p': [(0, 1, 1, 0), (3, 1, 0, 0)]}}},

    'timeout_then_background_still_holds_slot': {
        'scenario': {
            'label': '超时后仍占槽', 'span': 12,
            'pools': [{'key': 'p', 'slots': 1, 'windows': []}],
            'classes': [{'key': 'c', 'label': '类', 'deadline': 10, 'route': ['p']}],
            'requests': [{'key': 'long', 'class': 'c', 'at': 0, 'work': [4]},
                         {'key': 'next', 'class': 'c', 'at': 3, 'work': [1]}]},
        'policy': {
            'label': '单尝试短超时', 'queues': [{'key': 'p', 'waiting': 2}],
            'retries': [{'key': 'c', 'limit': 1, 'timeout': 2, 'backoff': 1}]},
        'expect': {
            'requests': [('long', 'attempt_timeout', 2), ('next', 'ok', 5)],
            'holds': [('p', 'long', 1, 1, 0, 4, 2),
                      ('p', 'next', 1, 1, 4, 5, 0)],
            'samples': {'p': [(0, 1, 1, 0), (3, 1, 1, 1), (4, 1, 1, 0), (5, 1, 0, 0)]}}},

    'queued_stale_attempt_must_not_take_slot': {
        'scenario': {
            'label': '到期排队不得占槽', 'span': 12,
            'pools': [{'key': 'p', 'slots': 1, 'windows': []}],
            'classes': [{'key': 'c', 'label': '类', 'deadline': 10, 'route': ['p']}],
            'requests': [{'key': 'hold', 'class': 'c', 'at': 0, 'work': [5]},
                         {'key': 'stale', 'class': 'c', 'at': 0, 'work': [1]},
                         {'key': 'next', 'class': 'c', 'at': 3, 'work': [1]}]},
        'policy': {
            'label': '单尝试短超时', 'queues': [{'key': 'p', 'waiting': 2}],
            'retries': [{'key': 'c', 'limit': 1, 'timeout': 2, 'backoff': 1}]},
        'expect': {
            'requests': [('hold', 'attempt_timeout', 2), ('stale', 'attempt_timeout', 2),
                         ('next', 'attempt_timeout', 5)],
            # stale 在 2ms 到期被撤下，从未占槽；next 在 3ms 入队后一直等到 5ms
            # 才拿到唯一槽位，但它的尝试期限 5ms 与分派同拍，期限先于分派。
            'holds': [('p', 'hold', 1, 1, 0, 5, 3)],
            'samples': {'p': [(0, 1, 1, 1), (2, 1, 1, 0), (3, 1, 1, 1), (5, 1, 0, 0)]}}},

    'capacity_zero_blocks_new_stage_same_tick': {
        'scenario': {
            'label': '降零同拍停派', 'span': 12,
            'pools': [{'key': 'p', 'slots': 2,
                       'windows': [{'start': 3, 'end': 5, 'slots': 0}]}],
            'classes': [{'key': 'c', 'label': '类', 'deadline': 8, 'route': ['p', 'p']}],
            'requests': [{'key': 'chain', 'class': 'c', 'at': 0, 'work': [3, 1]}]},
        'policy': {
            'label': '单尝试', 'queues': [{'key': 'p', 'waiting': 2}],
            'retries': [{'key': 'c', 'limit': 1, 'timeout': 8, 'backoff': 1}]},
        'expect': {
            # 3ms 同拍：完成阶段 1 后新阶段即便入队，也因降零容量得不到槽。
            'requests': [('chain', 'ok', 6)],
            'holds': [('p', 'chain', 1, 1, 0, 3, 0),
                      ('p', 'chain', 1, 2, 5, 6, 0)],
            'samples': {'p': [(0, 2, 1, 0), (3, 0, 0, 1), (5, 2, 1, 0), (6, 2, 0, 0)]}}},


    'backoff_at_deadline_opens_no_attempt': {
        'scenario': {
            'label': '退避落在期限', 'span': 10,
            'pools': [{'key': 'p', 'slots': 1, 'windows': []}],
            'classes': [{'key': 'c', 'label': '类', 'deadline': 5, 'route': ['p']}],
            'requests': [{'key': 'r', 'class': 'c', 'at': 0, 'work': [4]}]},
        'policy': {
            'label': '长退避', 'queues': [{'key': 'p', 'waiting': 0}],
            'retries': [{'key': 'c', 'limit': 2, 'timeout': 2, 'backoff': 3}]},
        'expect': {
            'requests': [('r', 'attempt_timeout', 2)],
            'holds': [('p', 'r', 1, 1, 0, 4, 2)],
            'samples': {'p': [(0, 1, 1, 0), (4, 1, 0, 0)]}}},

    'half_open_window_and_same_tick_arrival': {
        'scenario': {
            'label': '半开窗边界', 'span': 10,
            'pools': [{'key': 'p', 'slots': 2,
                       'windows': [{'start': 3, 'end': 5, 'slots': 1}]}],
            'classes': [{'key': 'c', 'label': '类', 'deadline': 9, 'route': ['p']}],
            'requests': [{'key': 'a', 'class': 'c', 'at': 0, 'work': [3]},
                         {'key': 'b', 'class': 'c', 'at': 0, 'work': [2]},
                         {'key': 'c', 'class': 'c', 'at': 3, 'work': [2]}]},
        'policy': {
            'label': '单尝试', 'queues': [{'key': 'p', 'waiting': 2}],
            'retries': [{'key': 'c', 'limit': 1, 'timeout': 9, 'backoff': 1}]},
        'expect': {
            'requests': [('a', 'ok', 3), ('b', 'ok', 2), ('c', 'ok', 5)],
            # b 先于 a 结束；但它们都在 0ms 占到常态两槽。3ms 起窗生效只剩一槽，
            # 此时 a 也结束，c 在 3ms 到达并与 a 完成同拍，仍按一槽放行。
            'holds': [('p', 'b', 1, 1, 0, 2, 0),
                      ('p', 'a', 1, 1, 0, 3, 0),
                      ('p', 'c', 1, 1, 3, 5, 0)],
            'samples': {'p': [(0, 2, 2, 0), (2, 2, 1, 0), (3, 1, 1, 0), (5, 2, 0, 0)]}}},
    'same_outcome_different_slot_accounting': {
        'scenario': {
            'label': '成功数相同但占槽不同', 'span': 12,
            'pools': [{'key': 'p', 'slots': 2, 'windows': []}],
            'classes': [{'key': 'c', 'label': '类', 'deadline': 10, 'route': ['p', 'p']}],
            'requests': [{'key': 'x', 'class': 'c', 'at': 0, 'work': [4, 2]}]},
        'policy': {
            'label': '短超时多次重试', 'queues': [{'key': 'p', 'waiting': 2}],
            'retries': [{'key': 'c', 'limit': 3, 'timeout': 2, 'backoff': 1}]},
        'expect': {
            # 逻辑终局与“提前释放槽”的错误实现相同：都只有 attempt_timeout。
            # 差异只在占槽时间与逐拍忙碌：正确实现三次尝试各占满 4ms，
            # 第三次尝试的 2ms 后台工作直到 10ms 仍在占槽。
            'requests': [('x', 'attempt_timeout', 8)],
            'holds': [('p', 'x', 1, 1, 0, 4, 2),
                      ('p', 'x', 2, 1, 3, 7, 2),
                      ('p', 'x', 3, 1, 6, 10, 2)],
            'samples': {'p': [(0, 2, 1, 0), (3, 2, 2, 0), (4, 2, 1, 0),
                              (6, 2, 2, 0), (7, 2, 1, 0), (10, 2, 0, 0)]},
            'counts_indistinguishable': True}},
    'same_outcome_stale_queue_slot': {
        'scenario': {
            'label': '终局相同但队列占槽不同', 'span': 20,
            'pools': [{'key': 'p', 'slots': 1, 'windows': []}],
            'classes': [{'key': 'c', 'label': '类', 'deadline': 10, 'route': ['p']}],
            'requests': [{'key': 'hold', 'class': 'c', 'at': 0, 'work': [12]},
                         {'key': 'stale', 'class': 'c', 'at': 1, 'work': [1]}]},
        'policy': {
            'label': '单尝试短超时', 'queues': [{'key': 'p', 'waiting': 5}],
            'retries': [{'key': 'c', 'limit': 1, 'timeout': 2, 'backoff': 1}]},
        'expect': {
            # stale 在 3ms 到期结束，终局与正确实现相同；但正确实现从 3ms 起
            # 不再为它保留队列位，错误实现会让它在 12ms 拿到空槽并再占 1ms。
            'requests': [('hold', 'attempt_timeout', 2), ('stale', 'attempt_timeout', 3)],
            'holds': [('p', 'hold', 1, 1, 0, 12, 10)],
            'samples': {'p': [(0, 1, 1, 0), (1, 1, 1, 1), (3, 1, 1, 0), (12, 1, 0, 0)]},
            'counts_indistinguishable': True}}}

def _plain(value):
    """把元组递归化为列表，便于和 JSON 形状的复演结果直接比较。"""
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def actual_signature(result):
    return {
        'requests': [[row['key'], row['result'], row['ended']]
                     for row in result['requests']],
        'holds': [[row['pool'], row['request'], row['attempt'], row['stage'],
                   row['start'], row['end'], row['after_timeout_ms']]
                  for row in result['holds']],
        'samples': {name: [[row['at'], row['slots'], row['busy'], row['waiting']]
                           for row in rows]
                    for name, rows in result['samples'].items()},
        'events': [[row['event'], row['at'],
                    {k: v for k, v in row.items() if k not in ('at', 'event', 'seq')}]
                   for row in result['events']],
    }


def compare_signatures(expected, actual):
    """返回人类可读的差异列表；空列表表示所选维度完全吻合。"""
    problems = []
    signature = actual_signature(actual)
    for dimension in ('requests', 'holds', 'samples', 'events'):
        if dimension not in expected:
            continue
        want = _plain(expected[dimension])
        got = signature[dimension]
        if want == got:
            continue
        if dimension == 'events':
            first = next(((index, seen, target)
                          for index, (seen, target) in enumerate(zip(got, want)) if seen != target),
                         ('长度不同', len(got), len(want)))
            problems.append(f'事件先后不符，首个差异 {first}')
        else:
            problems.append(f'{dimension} 不符：{got} != 预期 {want}')
    return problems
