"""跨边界位置的可重复扫描。

用固定种子在公开输入上限之内生成一批小录制，让下列竞争点彼此相邻或同拍：

- 完成与请求期限、单次尝试期限同拍；
- 队列尝试到期与分派同拍；
- 降容窗起止边界与容量恢复；
- 重试退避落在逻辑期限之前、恰好相等或之后；
- 池槽满、队列等待上限与队尾拒绝；
- 多池链式阶段与同池重复阶段。

每份输入都由独立模型与产品复演各自运行，并把逻辑终局、事件先后、每个池的
占槽片段与逐拍采样、池汇总和随后请求去向逐项比较。预期不是录下来的结果，
而是两边都从同一份公开文字独立推导；任一侧偏离即失败。
"""
import random

try:
    from .spec_model import Model
except ImportError:  # pragma: no cover - 直接执行脚本时的回退
    from spec_model import Model

POOLS = [
    {'key': 'a', 'slots': 3, 'windows': []},
    {'key': 'b', 'slots': 2, 'windows': [{'start': 3, 'end': 6, 'slots': 0}]},
    {'key': 'c', 'slots': 2, 'windows': [{'start': 5, 'end': 8, 'slots': 1},
                                         {'start': 8, 'end': 11, 'slots': 0}]},
]
CLASSES = [
    {'key': 'one', 'label': '一跳', 'deadline': 4, 'route': ['a']},
    {'key': 'two', 'label': '两跳', 'deadline': 7, 'route': ['a', 'b']},
    {'key': 'three', 'label': '三跳', 'deadline': 9, 'route': ['a', 'b', 'c']},
    {'key': 'loop', 'label': '同池两跳', 'deadline': 8, 'route': ['c', 'c']},
]
SPAN = 14


def make_input(seed):
    rng = random.Random(seed)
    requests = []
    for index in range(rng.randint(3, 12)):
        kind = rng.choice(CLASSES)
        requests.append({
            'key': f'r{index:02d}', 'class': kind['key'],
            'at': rng.randint(0, 10),
            'work': [rng.randint(1, 6) for _ in kind['route']]})
    queues = [{'key': pool['key'], 'waiting': rng.randint(0, 4)} for pool in POOLS]
    retries = [{'key': kind['key'], 'limit': rng.randint(1, 4),
                'timeout': rng.randint(1, 6), 'backoff': rng.randint(1, 4)}
               for kind in CLASSES]
    return ({'label': f'边界扫描 {seed}', 'span': SPAN, 'pools': POOLS,
             'classes': CLASSES, 'requests': requests},
            {'label': f'边界策略 {seed}', 'queues': queues, 'retries': retries})


def _events(result):
    return [{k: v for k, v in row.items() if k != 'seq'} for row in result['events']]


def _requests(result):
    return [{k: row[k] for k in ('key', 'class', 'at', 'deadline', 'ended', 'result')}
            for row in result['requests']]


def differences(model_result, product_result):
    """逐维度返回差异说明；相同则返回空列表。

    ``events`` 比较整条序列，因此“后台提前释放槽”“到期尝试再占槽”
    “降零同拍仍分派新阶段”即使最终成功数相同，也会在事件先后或采样上露出。
    """
    problems = []
    if _requests(model_result) != _requests(product_result):
        problems.append('逻辑终局或终局时刻不同')
    if _events(model_result) != _events(product_result):
        want, got = _events(model_result), _events(product_result)
        first = next(((index, a, b) for index, (a, b) in enumerate(zip(want, got)) if a != b),
                     ('长度不同', len(want), len(got)))
        problems.append(f'事件先后不同：{first}')
    if model_result['holds'] != product_result['holds']:
        problems.append('占槽片段不同')
    if model_result['samples'] != product_result['samples']:
        problems.append('逐拍池采样不同')
    if model_result['pools'] != product_result['pools']:
        problems.append('池汇总不同')
    # 显式核对每个请求的后续去向：尝试次数、每次尝试的起止与结果。
    a = [row['attempts'] for row in model_result['requests']]
    b = [row['attempts'] for row in product_result['requests']]
    if a != b:
        problems.append('随后请求的尝试去向不同')
    return problems


def replay_both(raw, policy, product=True):
    """独立模型与产品复演各跑一次。

    ``product=False`` 时只跑独立模型（产品复演一项为 None），供故障注入
    自证在不受产品代码影响的情况下核对断言。
    """
    from ebbguard.policies import normalize_policy
    from ebbguard.scenarios import normalize_scenario
    scenario = normalize_scenario(raw)
    rules = normalize_policy(policy, scenario)
    model = Model(scenario, rules)
    model.run()
    if not product:
        return scenario, rules, model.result(), None
    from ebbguard.replay import replay
    return scenario, rules, model.result(), replay(scenario, rules)
