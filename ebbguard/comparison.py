from .input_fields import Invalid


def compare(left, right):
    if left['scenario_id'] != right['scenario_id'] or left['ruleset'] != right['ruleset']:
        raise Invalid('策略对照需要同一份录制及同一复演规约')
    left_result, right_result = left['result'], right['result']
    before = {(r['class'], r['key'], r['occ']): r for r in left_result['requests']}
    after = {(r['class'], r['key'], r['occ']): r for r in right_result['requests']}
    changed = []
    for identity, a in before.items():
        b = after[identity]
        a_state = (a['result'], a['ended'], len(a['attempts']))
        b_state = (b['result'], b['ended'], len(b['attempts']))
        if a_state != b_state:
            changed.append({'key': a['key'], 'occ': a['occ'], 'class': a['class'],
                            'before': a_state, 'after': b_state})
    return {'scenario_id': left['scenario_id'], 'total_requests': len(before), 'changed': changed,
            'classes_before': left_result['counts'], 'classes_after': right_result['counts'],
            'pool_delta': {name: {metric: right_result['pools'][name][metric] - value
                                  for metric, value in counters.items()}
                           for name, counters in left_result['pools'].items()}}
