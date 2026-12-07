from .identity import digest
from .input_fields import Invalid, fields
from .replay import QUOTA_RULESET, RULESET
from .runs import run_record
from .scenarios import normalize_scenario


FORMAT = 'ebb-packet-v1'
SUPPORTED_RULESETS = (RULESET, QUOTA_RULESET)


def make_packet(scenario, run):
    body = {'format': FORMAT, 'scenario': scenario, 'run': run}
    return dict(body, digest=digest(body))


def validate_packet(packet):
    fields(packet, 'format scenario run digest', '交接包')
    if packet['format'] != FORMAT:
        raise Invalid('不支持的交接包格式')
    run = fields(packet['run'], 'ruleset scenario_id policy result', '交接包轮次')
    if run['ruleset'] not in SUPPORTED_RULESETS:
        raise Invalid('此实例不支持包内的复演规约')
    unsigned = {key: value for key, value in packet.items() if key != 'digest'}
    if digest(unsigned) != packet['digest']:
        raise Invalid('交接包摘要不匹配')
    scenario = normalize_scenario(packet['scenario'])
    if digest(scenario) != digest(packet['scenario']):
        raise Invalid('包内录制须使用规范形式')
    rebuilt = run_record(scenario, run['policy'])
    if digest(rebuilt) != digest(run):
        raise Invalid('按录制和策略复算所得的轮次与包内轮次不同')
    return scenario, rebuilt
