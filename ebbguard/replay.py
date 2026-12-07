from .attempts import Attempts
from .capacity import edges
from .clock import Clock, Phase
from .lifecycle import Request
from .observations import Observations
from .pools import Pool
from .results import assemble
from .traffic import occurrences
from .writes import WriteRegistry


RULESET = 'ebb-replay-v2'


def replay(scenario, policy):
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
    write_classes = {name for name, kind in classes.items() if kind['commit_stage']}
    registry = WriteRegistry(clock, observations, controller, classes, retry) if write_classes else None
    controller.writes = registry
    occ_marks = occurrences(scenario)
    requests = []
    for index, row in enumerate(scenario['requests']):
        occ, _ = occ_marks[index]
        requests.append(Request(row, classes[row['class']], retry[row['class']], occ=occ))
    for request in requests:
        clock.schedule(request.spec['at'], Phase.ARRIVAL, (request.key, request.occ, 1),
                       controller.arrive, request)

    for _ in clock.ticks():
        for pool in controller.pools.values():
            pool.settle()

    return assemble(scenario, requests, observations, registry)
