"""固定长度毫秒窗的入口放量档位试算。

档位 N 的口径：把录制时间轴从 0 起切成固定长度 ``window_ms`` 的半开窗
``[k*W, (k+1)*W)``；每个窗内按既有同拍次序（到达时刻、请求标识）取前 N 个
原始请求放行，其余在入口拦截。被挡请求仍是该类及时率分母中的原始请求，
但不产生尝试；放行请求完全沿用 :mod:`ebbguard.replay` 的原策略生命周期。

合格档位不保证连续：挡得少会带来更多下游重试，重试又可能在容量恢复后及时
成功，因此试算必须逐档复演、不得按单调性提前截断。
"""

from .replay import replay

TIER_KIND = 'ebb-tier-window-v1'


def window_index(at, window_ms):
    return at // window_ms


def window_plan(scenario, window_ms, tier):
    """生成某一档位的逐窗放行计划。

    返回结构同时供复演引擎（``admitted``/``entries``）和试算报告
    （``windows`` 中的逐请求名次与计数）使用。
    """
    grouped = {}
    for row in scenario['requests']:
        grouped.setdefault(window_index(row['at'], window_ms), []).append(row)

    windows = []
    admitted = {}
    entries = {}
    for index in sorted(grouped):
        rows = sorted(grouped[index], key=lambda row: (row['at'], row['key']))
        start = index * window_ms
        window_rows = []
        for rank, row in enumerate(rows):
            allowed = rank < tier
            entry = {'key': row['key'], 'class': row['class'], 'at': row['at'],
                     'window': index, 'rank': rank, 'admitted': allowed}
            window_rows.append(entry)
            admitted[row['key']] = allowed
            entries[row['key']] = entry
        windows.append({'index': index, 'start': start, 'end': start + window_ms,
                        'total': len(rows),
                        'admitted': sum(1 for entry in window_rows if entry['admitted']),
                        'blocked': sum(1 for entry in window_rows if not entry['admitted']),
                        'requests': window_rows})
    return {'kind': TIER_KIND, 'window_ms': window_ms, 'tier': tier,
            'windows': windows, 'admitted': admitted, 'entries': entries}


def tier_replay(scenario, policy, window_ms, tier):
    """按档位 N 做一次完整复演，返回窗口计划与规范复演结果。"""
    plan = window_plan(scenario, window_ms, tier)
    result = replay(scenario, policy, admission=plan)
    return {'plan': plan, 'result': result}


def plan_summary(plan):
    """供报告使用的精简窗口口径。"""
    return {'window_ms': plan['window_ms'], 'tier': plan['tier'],
            'windows': [{'index': w['index'], 'start': w['start'], 'end': w['end'],
                         'total': w['total'], 'admitted': w['admitted'], 'blocked': w['blocked']}
                        for w in plan['windows']],
            'blocked_keys': [entry['key'] for w in plan['windows']
                              for entry in w['requests'] if not entry['admitted']]}
