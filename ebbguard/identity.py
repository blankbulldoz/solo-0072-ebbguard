import hashlib
import json
import re

from .input_fields import Invalid

ADDRESS_RE = re.compile(r'[a-f0-9]{64}')


def check_address(value):
    if not isinstance(value, str) or not ADDRESS_RE.fullmatch(value):
        raise Invalid('演练对象编号须为 64 位摘要')
    return value


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False).encode('utf-8')


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def decode(payload):
    def unique_pairs(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise Invalid(f'JSON 字段重复：{key}')
            out[key] = value
        return out

    def reject_constant(value):
        raise Invalid(f'JSON 不支持 {value}')

    try:
        return json.loads(payload.decode('utf-8'), object_pairs_hook=unique_pairs,
                          parse_constant=reject_constant)
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, Invalid):
            raise
        raise Invalid('无法读取 UTF-8 JSON') from exc
