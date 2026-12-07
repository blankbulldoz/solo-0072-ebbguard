from .capacity import normalize_pools
from .input_fields import fields, integer, label
from .traffic import normalize_classes, normalize_requests


def normalize_scenario(value):
    fields(value, 'label span pools classes requests', '录制')
    span = integer(value['span'], '观测窗终点', 1, 120000)
    pools = normalize_pools(value['pools'], span)
    classes = normalize_classes(value['classes'], pools)
    class_map = {row['key']: row for row in classes}
    return {'label': label(value['label'], '录制名称'), 'span': span,
            'pools': list(pools.values()), 'classes': classes,
            'requests': normalize_requests(value['requests'], class_map, span)}
