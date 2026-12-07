from .capacity import capacity_view
from .comparison import compare
from .gates import assess
from .identity import digest
from .input_fields import Invalid, fields
from .packets import make_packet, validate_packet
from .reduction import parse_reduction_request, run_reduction
from .replay import RULESET
from .runs import run_record, run_view
from .scenarios import normalize_scenario
from .store import Store
from .traces import pool_trace, request_trace
from .traffic import demand_view


class Workbench:
    def __init__(self, database):
        self.store = Store(database)

    def catalog(self):
        return {kind + 's': self.store.list(kind)
                for kind in ('scenario', 'run', 'packet', 'reduction')}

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

    def reduce_recording(self, value):
        """预算化录制缩减：解析录制与两套策略，搜索最小配对见证并落盘可重跑对象。"""
        request = parse_reduction_request(value)
        params = dict(request['params'])
        if request['label']:
            params['label'] = request['label']

        if isinstance(request['scenario'], dict):
            scenario = normalize_scenario(request['scenario'])
            if request['scenario_id'] is not None and digest(scenario) != request['scenario_id']:
                raise Invalid('内联录制与 scenario_id 不是同一份规范录制')
        else:
            scenario = self.scenario(request['scenario_id'])

        if isinstance(request['before'], dict) and isinstance(request['after'], dict):
            before_value, after_value = request['before'], request['after']
        else:
            before_run = self.store.read('run', request['before_run_id'])
            after_run = self.store.read('run', request['after_run_id'])
            if before_run['ruleset'] != RULESET or after_run['ruleset'] != RULESET:
                raise Invalid('策略轮次须使用当前复演规约')
            scenario_id = digest(scenario)
            if (before_run['scenario_id'] != after_run['scenario_id']
                    or before_run['scenario_id'] != scenario_id):
                raise Invalid('缩减的两套策略轮次必须绑定同一份录制')
            before_value, after_value = before_run['policy'], after_run['policy']

        report = run_reduction(scenario, before_value, after_value, params)

        witness = report.get('witness')
        if witness is not None:
            reduced = witness['scenario']
            scenario_id, = self.store.save(('scenario', reduced, reduced['label']))
            before_run = run_record(reduced, before_value)
            after_run = run_record(reduced, after_value)
            before_run_id, after_run_id = self.store.save(
                ('run', before_run, before_run['policy']['label']),
                ('run', after_run, after_run['policy']['label']))
            witness['scenario_id'] = scenario_id
            witness['before_run_id'] = before_run_id
            witness['after_run_id'] = after_run_id

        deleted = witness['deleted_count'] if witness else 0
        caption = f"录制缩减 · {params['keep']}/{params['pool']} · 删 {deleted} 个可选请求"
        reduction_id, = self.store.save(('reduction', report, caption))
        return {'id': reduction_id, **report}

    def get_reduction(self, address):
        report = self.store.read('reduction', address)
        return {'id': address, **report}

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
