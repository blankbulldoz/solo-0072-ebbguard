from .attempts import Attempts
from .capacity import edges
from .clock import Clock, Phase
from .lifecycle import Request
from .observations import Observations
from .pools import Pool
from .results import assemble


RULESET = 'ebb-replay-v1'


def replay(scenario, policy):
    clock = Clock()
    observations = Observations(clock)
    controller = Attempts(clock, observations)
    queue_rows = {row['key']: row for row in policy['queues']}
    for spec in scenario['pools']:
        name = spec['key']
        queue = queue_rows[name]
        pool = Pool(spec, queue['waiting'], clock, observations, controller,
                    protection=queue.get('protection'))
        controller.pools[name] = pool
        for edge in sorted({0, *edges(spec)}):
            clock.schedule(edge, Phase.SUPPLY, (name,), pool.supply_changed)

    classes = {row['key']: row for row in scenario['classes']}
    retry = {row['key']: row for row in policy['retries']}
    requests = [Request(row, classes[row['class']], retry[row['class']]) for row in scenario['requests']]
    for request in requests:
        clock.schedule(request.spec['at'], Phase.ARRIVAL, (request.key, 1), controller.arrive, request)

    for _ in clock.ticks():
        for pool in controller.pools.values():
            pool.settle()

    return assemble(scenario, requests, observations)
