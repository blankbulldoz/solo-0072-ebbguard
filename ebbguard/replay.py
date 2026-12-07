from .attempts import Attempts
from .capacity import edges
from .clock import Clock, Phase
from .lifecycle import Request
from .observations import Observations
from .pools import Pool
from .quota import QuotaGate
from .results import assemble


RULESET = 'ebb-replay-v1'
QUOTA_RULESET = 'ebb-replay-quota-v1'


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
    requests = [Request(row, classes[row['class']], retry[row['class']]) for row in scenario['requests']]
    by_key = {request.key: request for request in requests}

    spec = policy.get('quota')
    if spec is not None:
        class_order = [row['key'] for row in scenario['classes']
                       if row['route'][0] == spec['pool']]
        gate = QuotaGate(
            spec, class_order, clock, observations,
            on_expired=lambda entry: controller.on_quota_expired(by_key[entry.request]),
            on_grant=lambda entry: controller.on_quota_granted(by_key[entry.request]))
        controller.gates[spec['pool']] = gate

    for request in requests:
        clock.schedule(request.spec['at'], Phase.ARRIVAL, (request.key, 1), controller.arrive, request)

    for _ in clock.ticks():
        for pool in controller.pools.values():
            pool.settle()

    result = assemble(scenario, requests, observations)
    if spec is not None:
        result['quota'] = quota_view(controller.gates)
    return result


def quota_view(gates):
    out = {}
    for name, gate in gates.items():
        out[name] = {
            'spec': gate.spec,
            'balance': gate.balance,
            'grants_by_class': gate.grants_by_class,
            'ledger': [
                {'at': row.at, 'refill': row.refill, 'balance_before': row.balance_before,
                 'balance_after': row.balance_after, 'granted': row.granted,
                 'expired': row.expired, 'deferred': row.deferred, 'conflicts': row.conflicts}
                for row in gate.ledger],
        }
    return out
