import re
from pathlib import Path

from .identity import decode
from .input_fields import Missing


ROOT = Path(__file__).resolve().parents[1]


def sample():
    return decode((ROOT / 'examples' / 'frontdoor.json').read_bytes())


def reduction_packs():
    """内置录制缩减校验包：联合删除陷阱例（前置争抢 C + 成对候选 A/B）。"""
    directory = ROOT / 'examples' / 'reductions'
    packs = []
    if directory.is_dir():
        for path in sorted(directory.glob('*.json')):
            packs.append(decode(path.read_bytes()))
    return {'packs': packs}


def asset(path):
    web = ROOT / 'web'
    if path == '/':
        page = (web / 'index.html').read_text(encoding='utf-8')
        page = re.sub(r'<!-- include:([a-z-]+) -->',
                      lambda match: (web / 'fragments' / (match[1] + '.html')).read_text(encoding='utf-8'), page)
        return 'text/html; charset=utf-8', page.encode('utf-8')
    match = re.fullmatch(r'/assets/([a-z-]+\.(css|js))', path)
    if match and (web / 'assets' / match[1]).is_file():
        mime = 'text/css' if match[2] == 'css' else 'text/javascript'
        return mime + '; charset=utf-8', (web / 'assets' / match[1]).read_bytes()
    raise Missing('找不到页面资源')
