from .input_fields import Missing


def request_trace(result, key):
    request = next((row for row in result['requests'] if row['key'] == key), None)
    if request is None:
        raise Missing(f'没有请求 {key}')
    return {'request': request, 'events': [row for row in result['events'] if row.get('request') == key],
            'holds': [row for row in result['holds'] if row['request'] == key]}


def pool_trace(result, key):
    if key not in result['samples']:
        raise Missing(f'没有资源池 {key}')
    return {'key': key, 'samples': result['samples'][key], 'metrics': result['pools'][key],
            'reservation': result.get('reservations', {}).get(key),
            'events': [row for row in result['events'] if row.get('pool') == key],
            'holds': [row for row in result['holds'] if row['pool'] == key]}
