from collections import Counter


def assemble(scenario, requests, observations):
    request_rows = [
        {'key': request.key, 'class': request.spec['class'], 'at': request.spec['at'],
         'deadline': request.deadline, 'ended': request.ended, 'result': request.result,
         'attempts': [{'number': attempt.number, 'start': attempt.started, 'end': attempt.ended,
                       'result': attempt.result} for attempt in request.attempts]}
        for request in requests]
    outcomes = {kind['key']: Counter() for kind in scenario['classes']}
    for row in request_rows:
        outcomes[row['class']][row['result']] += 1
    pools = {pool['key']: {'busy_ms': 0, 'after_timeout_ms': 0} for pool in scenario['pools']}
    for hold in observations.holds:
        row = pools[hold['pool']]
        row['busy_ms'] += hold['end'] - hold['start']
        row['after_timeout_ms'] += hold['after_timeout_ms']
    result = {'requests': request_rows, 'events': observations.events, 'holds': observations.holds,
              'samples': observations.samples,
              'counts': {key: dict(value) for key, value in outcomes.items()},
              'pools': pools, 'end': max(scenario['span'], observations.events[-1]['at'])}
    # 仅当至少一个池配置了保护时才新增摘要键；纯旧口径轮次的结果结构与历史完全一致，
    # 旧轮次和旧交接包可按原口径复算与核验。
    if any(stats['quota_configured'] is not None
           for stats in observations.reservation_stats.values()):
        result['reservations'] = observations.reservation_stats
    return result
