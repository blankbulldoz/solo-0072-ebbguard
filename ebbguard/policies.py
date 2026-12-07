from .input_fields import Invalid, fields, integer, key, label, sequence, unique
from .quota import POLICIES


def normalize_quota(value, scenario):
    fields(value, 'pool amount period_ms ticks max_balance max_wait_ms policy alert_classes initial',
           '共享额度')
    pool = key(value['pool'], '共享额度对应的入口池编号')
    pool_keys = {row['key'] for row in scenario['pools']}
    if pool not in pool_keys:
        raise Invalid('共享额度必须引用录制中的入口池')
    class_keys = {row['key'] for row in scenario['classes']}
    alert_classes = []
    for name in sequence(value['alert_classes'], '告警类', 0, 12):
        name = key(name, '告警类编号')
        if name not in class_keys:
            raise Invalid('告警类引用了未知请求类')
        alert_classes.append(name)
    if len(set(alert_classes)) != len(alert_classes):
        raise Invalid('告警类编号重复')
    policy = value['policy']
    if policy not in POLICIES:
        raise Invalid('共享额度交接策略须为 ' + ' 或 '.join(POLICIES))
    ticks = integer(value['ticks'], '补给批次数', 1, 1000)
    period = integer(value['period_ms'], '补给节拍毫秒', 1, 10000)
    amount = integer(value['amount'], '每拍补额', 1, 64)
    max_balance = integer(value['max_balance'], '余量上限', 1, 64)
    max_wait = integer(value['max_wait_ms'], '退避后最多再等毫秒', 1, 100000)
    initial = integer(value['initial'], '初始余量', 0, max_balance)
    return {'pool': pool, 'amount': amount, 'period_ms': period, 'ticks': ticks,
            'max_balance': max_balance, 'max_wait_ms': max_wait, 'policy': policy,
            'alert_classes': alert_classes, 'initial': initial}


def normalize_policy(value, scenario):
    expected = 'label queues retries'
    optional = None
    if isinstance(value, dict) and 'quota' in value:
        expected += ' quota'
        optional = value['quota']
    fields(value, expected, '策略')
    queues = []
    for row in sequence(value['queues'], '队列控制', 1, 8):
        fields(row, 'key waiting', '队列控制')
        queues.append({'key': key(row['key'], '队列对应的池编号'),
                       'waiting': integer(row['waiting'], '等待上限', 0, 400)})
    retries = []
    for row in sequence(value['retries'], '尝试控制', 1, 12):
        fields(row, 'key limit timeout backoff', '尝试控制')
        retries.append({'key': key(row['key'], '尝试对应的类编号'),
                        'limit': integer(row['limit'], '总尝试次数', 1, 5),
                        'timeout': integer(row['timeout'], '单次期限', 1, 10000),
                        'backoff': integer(row['backoff'], '重试退避', 1, 10000)})
    queues = unique(queues, '队列控制')
    retries = unique(retries, '尝试控制')
    if queues.keys() != {row['key'] for row in scenario['pools']}:
        raise Invalid('队列控制必须恰好覆盖录制的所有资源池')
    if retries.keys() != {row['key'] for row in scenario['classes']}:
        raise Invalid('尝试控制必须恰好覆盖录制的所有请求类')
    policy = {'label': label(value['label'], '策略名称'), 'queues': list(queues.values()),
              'retries': list(retries.values())}
    if optional is not None:
        policy['quota'] = normalize_quota(optional, scenario)
    return policy
