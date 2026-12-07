from collections import Counter


def assemble(scenario, requests, observations, registry):
    write_rows = []
    if registry is not None:
        write_rows = registry.ledger()
    role_by_occ = {}
    for row in write_rows:
        role_by_occ[(row['class'], row['key'], row['leader_occ'])] = {
            'role': 'leader', 'op_id': row['op_id'], 'committed_at': row['committed_at']}
        for waiter_occ in row['waiter_occ']:
            record = role_by_occ.setdefault((row['class'], row['key'], waiter_occ), {
                'role': 'shared', 'op_id': row['op_id'], 'committed_at': row['committed_at']})
            record['waited'] = True
        for reuse in row['reused']:
            if reuse['mode'] == 'retained':
                role_by_occ[(row['class'], row['key'], reuse['occ'])] = {
                    'role': 'retained', 'op_id': row['op_id'], 'committed_at': row['committed_at'],
                    'reused_at': reuse['at']}

    request_rows = []
    for request in requests:
        row = {'key': request.key, 'occ': request.occ, 'class': request.spec['class'],
               'at': request.spec['at'], 'deadline': request.deadline, 'ended': request.ended,
               'result': request.result,
               'attempts': [{'number': attempt.number, 'start': attempt.started, 'end': attempt.ended,
                             'result': attempt.result} for attempt in request.attempts]}
        if request.kind['commit_stage'] and request.result == 'ok':
            row['write'] = role_by_occ.get((request.spec['class'], request.key, request.occ))
        request_rows.append(row)

    outcomes = {kind['key']: Counter() for kind in scenario['classes']}
    for row in request_rows:
        outcomes[row['class']][row['result']] += 1
    pools = {pool['key']: {'busy_ms': 0, 'after_timeout_ms': 0} for pool in scenario['pools']}
    for hold in observations.holds:
        row = pools[hold['pool']]
        row['busy_ms'] += hold['end'] - hold['start']
        row['after_timeout_ms'] += hold['after_timeout_ms']
    write_summary = None
    if registry is not None:
        write_pools = {kind['route'][kind['commit_stage'] - 1]
                       for kind in scenario['classes'] if kind['commit_stage']}
        write_summary = {
            'side_effects': sum(row['side_effect'] for row in write_rows),
            'retained_reuses': sum(1 for row in write_rows
                                   for reuse in row['reused'] if reuse['mode'] == 'retained'),
            'shared_waits': sum(len(row['waiter_occ']) for row in write_rows),
            'write_pools': sorted(write_pools)}
    return {'requests': request_rows, 'events': observations.events, 'holds': observations.holds,
            'samples': observations.samples, 'counts': {key: dict(value) for key, value in outcomes.items()},
            'pools': pools, 'writes': {'ledger': write_rows, 'summary': write_summary},
            'end': max(scenario['span'], observations.events[-1]['at'])}
