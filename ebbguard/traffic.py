from collections import Counter

from .input_fields import Invalid, fields, integer, key, label, sequence, unique


def normalize_classes(values, pools):
    out = []
    for row in sequence(values, '请求类', 1, 12):
        fields(row, 'key label deadline route', '请求类')
        route = [key(pool, '路由池编号') for pool in sequence(row['route'], '阶段路由', 1, 4)]
        if not set(route) <= pools.keys():
            raise Invalid('阶段路由包含未知资源池')
        out.append({'key': key(row['key'], '请求类编号'), 'label': label(row['label'], '请求类名称'),
                    'deadline': integer(row['deadline'], '调用方期限', 1, 10000), 'route': route})
    return unique(out, '请求类')


def normalize_requests(values, classes, span):
    out = []
    for row in sequence(values, '原始请求', 1, 400):
        fields(row, 'key class at work', '原始请求')
        class_key = key(row['class'], '请求类编号')
        if class_key not in classes:
            raise Invalid('原始请求引用了未知请求类')
        route = classes[class_key]['route']
        durations = sequence(row['work'], '阶段耗时', len(route), len(route))
        out.append({'key': key(row['key'], '原始请求编号'), 'class': class_key,
                    'at': integer(row['at'], '到达时刻', 0, span - 1),
                    'work': [integer(ms, '阶段耗时', 1, 10000) for ms in durations]})
    return sorted(unique(out, '原始请求').values(), key=lambda row: (row['at'], row['key']))


def demand_view(scenario):
    classes = {row['key']: row for row in scenario['classes']}
    demand = Counter((r['at'], r['class']) for r in scenario['requests'])
    return [{'at': at, 'class': kind, 'first_pool': classes[kind]['route'][0], 'arrivals': count}
            for (at, kind), count in sorted(demand.items())]
