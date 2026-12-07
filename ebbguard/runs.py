from .identity import digest
from .policies import normalize_policy
from .replay import RULESET, replay


def run_record(scenario, policy_value):
    policy = normalize_policy(policy_value, scenario)
    return {'ruleset': RULESET, 'scenario_id': digest(scenario), 'policy': policy, 'result': replay(scenario, policy)}


def run_view(run, address):
    result = run['result']
    return {'id': address, 'scenario_id': run['scenario_id'], 'ruleset': run['ruleset'],
            'policy': run['policy'], 'counts': result['counts'], 'pools': result['pools'],
            'writes': result['writes'], 'requests': result['requests'], 'end': result['end']}
