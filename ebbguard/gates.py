from .input_fields import Invalid, fields, integer, key, sequence, unique


def assess(result, value):
    fields(value, 'timely max_after_timeout_ms', '放行门槛')
    requirements = []
    for row in sequence(value['timely'], '类门槛', 1, 12):
        fields(row, 'key min_bps', '类门槛')
        requirements.append({'key': key(row['key'], '请求类编号'),
                             'min_bps': integer(row['min_bps'], '及时率基点', 0, 10000)})
    requirements = unique(requirements, '类门槛')
    counts = result['counts']
    if requirements.keys() != counts.keys():
        raise Invalid('及时率门槛须恰好覆盖该轮次的所有请求类')
    rows = []
    for name, goals in requirements.items():
        total = sum(counts[name].values())
        ok = counts[name].get('ok', 0)
        need = goals['min_bps']
        status = 'unknown' if total == 0 else 'pass' if ok * 10000 >= need * total else 'fail'
        rows.append({'key': name, 'ok': ok, 'total': total, 'min_bps': need, 'status': status})
    cap = integer(value['max_after_timeout_ms'], '超时后槽位毫秒上限', 0, 100000000)
    cost = sum(pool['after_timeout_ms'] for pool in result['pools'].values())
    statuses = {row['status'] for row in rows}
    status = 'fail' if cost > cap or 'fail' in statuses else 'unknown' if 'unknown' in statuses else 'pass'
    return {'status': status, 'classes': rows, 'after_timeout_ms': cost, 'max_after_timeout_ms': cap}
