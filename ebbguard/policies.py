from .input_fields import Invalid, fields, integer, key, label, sequence, unique


PROTECTION_KEYS = {'class', 'reserve', 'max_borrow_ms', 'max_extra_wait_ms'}


def normalize_protection(block, pool_key, pool, classes):
    """单个池的可选保留配额配置；缺省即原 FIFO 口径。

    reserve 为保留配额，规范化时不得超过池的常态槽位（当前容量只会因降容窗更低，
    调度时还会按当时容量再次封顶）；两个借用约束均可独立省略。
    """
    if not isinstance(block, dict):
        raise Invalid(f'队列 {pool_key} 的保护配置须为对象')
    if not {'class', 'reserve'} <= block.keys() or not block.keys() <= PROTECTION_KEYS:
        raise Invalid(f'队列 {pool_key} 的保护配置字段应为 class、reserve，'
                      '可选 max_borrow_ms、max_extra_wait_ms')
    class_key = key(block['class'], f'队列 {pool_key} 的保护类编号')
    if class_key not in classes:
        raise Invalid(f'队列 {pool_key} 保护配置引用了未知请求类：{class_key}')
    if pool_key not in classes[class_key]['route']:
        raise Invalid(f'保护类 {class_key} 的路由必须经过资源池 {pool_key}')
    reserve = integer(block['reserve'], f'队列 {pool_key} 的保留配额', 0, pool['slots'])
    protection = {'class': class_key, 'reserve': reserve}
    if 'max_borrow_ms' in block:
        protection['max_borrow_ms'] = integer(
            block['max_borrow_ms'], f'队列 {pool_key} 的单次借用时长上限', 1, 10000)
    if 'max_extra_wait_ms' in block:
        protection['max_extra_wait_ms'] = integer(
            block['max_extra_wait_ms'], f'队列 {pool_key} 的保护请求额外等待上限', 0, 100000)
    return protection


def normalize_policy(value, scenario):
    fields(value, 'label queues retries', '策略')
    pools = {row['key']: row for row in scenario['pools']}
    classes = {row['key']: row for row in scenario['classes']}
    queues = []
    for row in sequence(value['queues'], '队列控制', 1, 8):
        if not isinstance(row, dict) or not {'key', 'waiting'} <= row.keys() \
                or not row.keys() <= {'key', 'waiting', 'protection'}:
            raise Invalid('队列控制的字段应为 key、waiting，可选 protection')
        queue = {'key': key(row['key'], '队列对应的池编号'),
                 'waiting': integer(row['waiting'], '等待上限', 0, 400)}
        if row.get('protection') is not None:
            queue['protection'] = normalize_protection(
                row['protection'], queue['key'], pools[queue['key']], classes)
        queues.append(queue)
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
    return {'label': label(value['label'], '策略名称'), 'queues': list(queues.values()),
            'retries': list(retries.values())}
