from .buckets import normalize_review, run_review
from .capacity import capacity_view
from .comparison import compare
from .gates import assess
from .identity import digest
from .input_fields import fields
from .packets import make_packet, validate_packet
from .runs import run_record, run_view
from .scenarios import normalize_scenario
from .store import Store
from .traces import pool_trace, request_trace
from .traffic import demand_view


class Workbench:
    def __init__(self, database):
        self.store = Store(database)

    def catalog(self):
        return {kind + 's': self.store.list(kind) for kind in ('scenario', 'run', 'packet', 'review')}

    def admit(self, value):
        scenario = normalize_scenario(value)
        address, = self.store.save(('scenario', scenario, scenario['label']))
        return {'id': address, 'scenario': scenario}

    def scenario(self, address):
        return self.store.read('scenario', address)

    def demand(self, address):
        return demand_view(self.scenario(address))

    def capacity(self, address):
        return capacity_view(self.scenario(address))

    def launch(self, value):
        fields(value, 'scenario_id policy', '复演')
        scenario = self.scenario(value['scenario_id'])
        run = run_record(scenario, value['policy'])
        address, = self.store.save(('run', run, run['policy']['label']))
        return run_view(run, address)

    def get_run(self, address):
        return run_view(self.store.read('run', address), address)

    def request_trace(self, run, key):
        return request_trace(self.store.read('run', run)['result'], key)

    def pool_trace(self, run, key):
        return pool_trace(self.store.read('run', run)['result'], key)

    def comparison(self, value):
        fields(value, 'before after', '策略对照')
        return compare(self.store.read('run', value['before']), self.store.read('run', value['after']))

    def gate(self, value):
        fields(value, 'run_id limits', '放行复核')
        return assess(self.store.read('run', value['run_id'])['result'], value['limits'])

    def review(self, value):
        spec = normalize_review(value)
        outcome = run_review(spec)
        markers = {'pass': '通过明细', 'fail': '未通过明细', 'unknown': '存疑明细'}
        for status, witness in outcome['witnesses'].items():
            if witness is None:
                continue
            scenario = dict(witness['scenario'], label=f"{spec['label'][:60]} · {markers[status]}")
            run = dict(witness['run'], scenario_id=digest(scenario))
            scenario_id, run_id = self.store.save(
                ('scenario', scenario, scenario['label']), ('run', run, run['policy']['label']))
            outcome['witnesses'][status] = {'scenario_id': scenario_id, 'run_id': run_id,
                                            'gate': witness['gate'], 'scenario': scenario}
        outcome['order'] = spec
        address, = self.store.save(('review', outcome, spec['label']))
        return {'id': address, **outcome}

    def get_review(self, address):
        return self.store.read('review', address)

    def freeze(self, value):
        fields(value, 'run_id', '封存交接包')
        run = self.store.read('run', value['run_id'])
        packet = make_packet(self.scenario(run['scenario_id']), run)
        address, = self.store.save(('packet', packet, run['policy']['label']))
        return {'id': address, 'digest': packet['digest']}

    def packet(self, address):
        return self.store.read('packet', address)

    def verify(self, packet):
        scenario, run = validate_packet(packet)
        return {'verified': True, 'scenario_id': digest(scenario), 'run_id': digest(run)}

    def restore(self, packet):
        scenario, run = validate_packet(packet)
        scenario_id, run_id, packet_id = self.store.save(
            ('scenario', scenario, scenario['label']), ('run', run, run['policy']['label']),
            ('packet', packet, run['policy']['label']))
        return {'scenario_id': scenario_id, 'run_id': run_id, 'packet_id': packet_id}
