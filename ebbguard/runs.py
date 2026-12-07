from .identity import digest
from .policies import normalize_policy
from .replay import QUOTA_RULESET, RULESET, replay


def run_record(scenario, policy_value):
    policy = normalize_policy(policy_value, scenario)
    ruleset = QUOTA_RULESET if 'quota' in policy else RULESET
    return {'ruleset': ruleset, 'scenario_id': digest(scenario),
            'policy': policy, 'result': replay(scenario, policy)}


def run_view(run, address):
    result = run['result']
    view = {'id': address, 'scenario_id': run['scenario_id'], 'ruleset': run['ruleset'],
            'policy': run['policy'], 'counts': result['counts'], 'pools': result['pools'],
            'requests': result['requests'], 'events': result['events'], 'end': result['end']}
    if 'quota' in result:
        view['quota'] = result['quota']
    return view
