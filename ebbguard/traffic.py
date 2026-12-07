from collections import Counter

from .input_fields import Invalid, fields, integer, key, label, sequence


def normalize_classes(values, pools):
    out = []
    for row in sequence(values, '请求类', 1, 12):
        fields(row, 'key label deadline route commit_stage', '请求类')
        route = [key(pool, '路由池编号') for pool in sequence(row['route'], '阶段路由', 1, 4)]
        if not set(route) <= pools.keys():
            raise Invalid('阶段路由包含未知资源池')
        commit_stage = integer(row['commit_stage'], '副作用提交阶段', 0, len(route))
        if commit_stage != 0 and commit_stage != len(route):
            raise Invalid('副作用提交阶段须为 0（只读类）或路由末段（写入类）')
        out.append({'key': key(row['key'], '请求类编号'), 'label': label(row['label'], '请求类名称'),
                    'deadline': integer(row['deadline'], '调用方期限', 1, 10000), 'route': route,
                    'commit_stage': commit_stage})
    names = {}
    for row in out:
        if row['key'] in names:
            raise Invalid(f'请求类编号重复：{row["key"]}')
        names[row['key']] = row
    return list(names.values())


def normalize_requests(values, classes, span):
    out = []
    for row in sequence(values, '原始请求', 1, 400):
        fields(row, 'key class at work', '原始请求')
        class_key = key(row['class'], '请求类编号')
        if class_key not in classes:
            raise Invalid('原始请求引用了未知请求类')
        request_key = key(row['key'], '原始请求编号')
        route = classes[class_key]['route']
        durations = sequence(row['work'], '阶段耗时', len(route), len(route))
        out.append({'key': request_key, 'class': class_key,
                    'at': integer(row['at'], '到达时刻', 0, span - 1),
                    'work': [integer(ms, '阶段耗时', 1, 10000) for ms in durations]})
    out.sort(key=lambda row: (row['at'], row['class'], row['key']))
    return out


def occurrences(scenario):
    """为规范化录制的每个请求分配同 (类, 键) 内从 1 起的到达序号。"""
    serial = Counter()
    groups = Counter((row['class'], row['key']) for row in scenario['requests'])
    marks = {}
    for index, row in enumerate(scenario['requests']):
        identity = (row['class'], row['key'])
        serial[identity] += 1
        marks[index] = (serial[identity], groups[identity])
    return marks


def demand_view(scenario):
    classes = {row['key']: row for row in scenario['classes']}
    demand = Counter((r['at'], r['class']) for r in scenario['requests'])
    return [{'at': at, 'class': kind, 'first_pool': classes[kind]['route'][0], 'arrivals': count}
            for (at, kind), count in sorted(demand.items())]
