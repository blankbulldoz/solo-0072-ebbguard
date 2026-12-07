from .input_fields import Invalid, Missing


def request_trace(result, key, occ=None, class_key=None):
    matches = [row for row in result['requests'] if row['key'] == key]
    if class_key is not None:
        matches = [row for row in matches if row['class'] == class_key]
        if not matches:
            raise Missing(f'没有请求类 {class_key} 下的请求 {key}')
    if not matches:
        raise Missing(f'没有请求 {key}')
    if occ is not None:
        matches = [row for row in matches if row['occ'] == occ]
        if not matches:
            raise Missing(f'没有请求 {key} 的第 {occ} 次到达')
    if class_key is None and len({row['class'] for row in matches}) > 1:
        raise Invalid(f'请求 {key} 跨多个请求类，请按类追查')
    identity = {(row['class'], row['key'], row['occ']) for row in matches}
    plain = {(row['key'], row['occ']) for row in matches}
    events = []
    for row in result['events']:
        if (row.get('class'), row.get('request'), row.get('occ')) in identity:
            events.append(row)
        elif (row.get('op_class'), row.get('request'), row.get('occ')) in identity:
            events.append(row)
        elif 'class' not in row and 'op_class' not in row \
                and (row.get('request'), row.get('occ')) in plain:
            events.append(row)
    holds = [row for row in result['holds']
             if (row['class'], row['request'], row['occ']) in identity]
    return {'request': matches[0] if len(matches) == 1 else None,
            'requests': matches, 'events': events, 'holds': holds}


def pool_trace(result, key):
    if key not in result['samples']:
        raise Missing(f'没有资源池 {key}')
    return {'key': key, 'samples': result['samples'][key], 'metrics': result['pools'][key],
            'events': [row for row in result['events'] if row.get('pool') == key],
            'holds': [row for row in result['holds'] if row['pool'] == key]}
