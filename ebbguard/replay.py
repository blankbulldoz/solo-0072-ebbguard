from .attempts import Attempts
from .capacity import edges
from .clock import Clock, Phase
from .lifecycle import Request
from .observations import Observations
from .pools import Pool
from .results import assemble


RULESET = 'ebb-replay-v1'


def replay(scenario, policy, admission=None):
    """复演一份录制。

    admission 为档位试算生成的入口计划（含 ``admitted`` 与 ``entries``）；
    缺省（None）时全部原始请求照常入场，保持既有轮次与交接包语义不变。
    被挡请求在其到达同拍终结为 entry_blocked，不安排期限、不创建尝试，
    但仍进入结果计数分母。
    """
    clock = Clock()
    observations = Observations(clock)
    controller = Attempts(clock, observations)
    waiting = {row['key']: row['waiting'] for row in policy['queues']}
    for spec in scenario['pools']:
        name = spec['key']
        pool = Pool(spec, waiting[name], clock, observations, controller)
        controller.pools[name] = pool
        for edge in sorted({0, *edges(spec)}):
            clock.schedule(edge, Phase.SUPPLY, (name,), pool.supply_changed)

    classes = {row['key']: row for row in scenario['classes']}
    retry = {row['key']: row for row in policy['retries']}
    requests = [Request(row, classes[row['class']], retry[row['class']]) for row in scenario['requests']]
    admitted = admission['admitted'] if admission is not None else None
    entries = admission['entries'] if admission is not None else {}
    for request in requests:
        allowed = True if admitted is None else admitted.get(request.key, True)
        if allowed:
            clock.schedule(request.spec['at'], Phase.ARRIVAL, (request.key, 1), controller.arrive, request)
        else:
            entry = entries.get(request.key, {})
            clock.schedule(request.spec['at'], Phase.ARRIVAL, (request.key, 0),
                           controller.block_entry, request, entry)

    for _ in clock.ticks():
        for pool in controller.pools.values():
            pool.settle()

    return assemble(scenario, requests, observations)
