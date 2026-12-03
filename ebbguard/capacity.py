from .input_fields import Invalid, fields, integer, key, sequence, unique


def normalize_pool(value, span):
    fields(value, 'key slots windows', '资源池')
    slots = integer(value['slots'], '常态槽位', 1, 64)
    windows = []
    for window in sequence(value['windows'], '降容窗', upper=24):
        fields(window, 'start end slots', '降容窗')
        start = integer(window['start'], '窗起点', 0, span - 1)
        end = integer(window['end'], '窗终点', start + 1, span)
        windows.append({'start': start, 'end': end,
                        'slots': integer(window['slots'], '降容槽位', 0, slots - 1)})
    windows.sort(key=lambda window: window['start'])
    if any(left['end'] > right['start'] for left, right in zip(windows, windows[1:])):
        raise Invalid('同一资源池的降容窗不能重叠')
    return {'key': key(value['key'], '资源池编号'), 'slots': slots, 'windows': windows}


def normalize_pools(values, span):
    return unique((normalize_pool(row, span) for row in sequence(values, '资源池', 1, 8)), '资源池')


def slots_at(pool, at):
    for window in pool['windows']:
        if at < window['start']:
            break
        if at < window['end']:
            return window['slots']
    return pool['slots']


def edges(pool):
    return sorted({edge for w in pool['windows'] for edge in (w['start'], w['end'])})


def capacity_view(scenario):
    out = []
    for pool in scenario['pools']:
        bounds = sorted({0, scenario['span'], *edges(pool)})
        out.append({'key': pool['key'], 'segments': [
            {'start': start, 'end': end, 'slots': slots_at(pool, start)}
            for start, end in zip(bounds, bounds[1:])]})
    return out
