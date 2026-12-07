import re


class Invalid(ValueError):
    """输入不符合公开约定。"""


class Missing(LookupError):
    """指定的演练对象不存在。"""


def fields(value, required, label):
    if not isinstance(value, dict) or value.keys() != set(required.split()):
        raise Invalid(f'{label}的字段应为 {required}')
    return value


def sequence(value, label, lower=0, upper=400):
    if not isinstance(value, list) or not lower <= len(value) <= upper:
        raise Invalid(f'{label}的条数须为 {lower}–{upper}')
    return value


def integer(value, label, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise Invalid(f'{label}须为 {lower}–{upper} 的整数')
    return value


def flag(value, label):
    if type(value) is not bool:
        raise Invalid(f'{label}须为布尔值')
    return value


def key(value, label):
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}', value):
        raise Invalid(f'{label}须为 1–40 位字母、数字、短横线或下划线，首位为字母或数字')
    return value


def label(value, name):
    if not isinstance(value, str) or not value.strip() or len(value) > 80:
        raise Invalid(f'{name}须为不超过 80 字的非空字符串')
    value = value.strip()
    if not value.isprintable():
        raise Invalid(f'{name}须为可显示的文字')
    return value


def unique(items, name):
    out = {}
    for item in items:
        if item['key'] in out:
            raise Invalid(f'{name}编号重复：{item["key"]}')
        out[item['key']] = item
    return dict(sorted(out.items()))
