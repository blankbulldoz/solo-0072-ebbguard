import re

from .input_fields import Invalid, Missing


ADDRESS = r'[a-f0-9]{64}'
KEY = r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}'
PREFIX = '/api/ebb/'


def address(value):
    if not isinstance(value, str) or not re.fullmatch(ADDRESS, value):
        raise Invalid('演练对象编号须为 64 位摘要')
    return value


class Api:
    def __init__(self, app, sample, reduction_samples=None):
        self.app = app
        self.reduction_samples = reduction_samples
        self.get_routes = [
            ('catalog', app.catalog), ('sample', sample),
            ('reduction-samples', self.reduction_sample_view),
            (fr'scenarios/({ADDRESS})', app.scenario),
            (fr'scenarios/({ADDRESS})/demand', app.demand),
            (fr'scenarios/({ADDRESS})/capacity', app.capacity),
            (fr'runs/({ADDRESS})', app.get_run),
            (fr'runs/({ADDRESS})/requests/({KEY})', app.request_trace),
            (fr'runs/({ADDRESS})/pools/({KEY})', app.pool_trace),
            (fr'reductions/({ADDRESS})', app.get_reduction),
            (fr'packets/({ADDRESS})', app.packet),
        ]
        self.post_routes = {
            'scenarios': (201, app.admit, ()), 'runs': (201, app.launch, ('scenario_id',)),
            'compare': (200, app.comparison, ('before', 'after')), 'gates': (200, app.gate, ('run_id',)),
            'reductions': (200, app.reduce_recording, ()),
            'reduce': (200, app.reduce_recording, ()),
            'packets': (201, app.freeze, ('run_id',)), 'verify': (200, app.verify, ()),
            'restore': (201, app.restore, ()),
        }

    def reduction_sample_view(self):
        if self.reduction_samples is None:
            raise Missing('没有内置录制缩减样例包')
        return self.reduction_samples()

    def get(self, path):
        for expression, fn in self.get_routes:
            match = re.fullmatch(expression, path)
            if match:
                return 200, fn(*match.groups())
        raise Missing('找不到指定的演练接口')

    def post(self, path, value):
        if path not in self.post_routes:
            raise Missing('找不到指定的演练接口')
        status, fn, keys = self.post_routes[path]
        if isinstance(value, dict):
            for key in keys:
                if key in value:
                    address(value[key])
        return status, fn(value)
