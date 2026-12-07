from .input_fields import Invalid, fields, integer, key, label, sequence, unique


def normalize_policy(value, scenario):
    fields(value, 'label queues retries', '策略')
    queues = []
    for row in sequence(value['queues'], '队列控制', 1, 8):
        fields(row, 'key waiting', '队列控制')
        queues.append({'key': key(row['key'], '队列对应的池编号'),
                       'waiting': integer(row['waiting'], '等待上限', 0, 400)})
    retries = []
    for row in sequence(value['retries'], '尝试控制', 1, 12):
        fields(row, 'key limit timeout backoff retain_ms duplicate', '尝试控制')
        duplicate = key(row['duplicate'], '重复请求处置')
        if duplicate not in ('wait', 'backoff'):
            raise Invalid('重复请求处置须为 wait 或 backoff')
        retries.append({'key': key(row['key'], '尝试对应的类编号'),
                        'limit': integer(row['limit'], '总尝试次数', 1, 5),
                        'timeout': integer(row['timeout'], '单次期限', 1, 10000),
                        'backoff': integer(row['backoff'], '重试退避', 1, 10000),
                        'retain_ms': integer(row['retain_ms'], '结果保留毫秒', 0, 120000),
                        'duplicate': duplicate})
    queues = unique(queues, '队列控制')
    retries = unique(retries, '尝试控制')
    if queues.keys() != {row['key'] for row in scenario['pools']}:
        raise Invalid('队列控制必须恰好覆盖录制的所有资源池')
    if retries.keys() != {row['key'] for row in scenario['classes']}:
        raise Invalid('尝试控制必须恰好覆盖录制的所有请求类')
    return {'label': label(value['label'], '策略名称'), 'queues': list(queues.values()),
            'retries': list(retries.values())}
