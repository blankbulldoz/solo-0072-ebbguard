"""录制缩减的有界生产流程检查：真实 HTTP 入口 + 联合删除校验例。

运行：``python3 -m examples.reduce_walk``

校验主线（对应值班员的一次配对复演预算作业）：
- 内置 ``joint-contention`` 例：必须保留前置争抢 C；单删 A、单删 B 都不
  成立（窗内池差值 10、11 < 下限 12），联删 A+B 成立（差值 16），
  最小见证只剩 {C,K}；预算 64 穷尽 8 个删除集合，证明 global 最小性。
- 缩减只删请求行：容量、时间、类、池与幸存请求逐字段照旧；见证录制可
  重新收录（同一内容摘要），并在两个策略下经公开 /runs 重跑得到同一
  轮次摘要；/compare 显示 K 的旧成功/候选失败翻转。
- 见证两侧轮次可封存交接包，在独立实例 verify 与 restore 后仍可追查。
- 预算语义：budget=2 只查根与首个单删，返回当前全量见证与续验前沿
  （含未试的 {A,B} 联删）；budget=7 已能发现联删但不给出最小性证明；
  budget=8 完成全部 8 集合。支持 run id 配对输入、别名路由、目录存档、
  报告确定性与全部主要非法输入 400/404。
"""
import json
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ebbguard.identity import decode, encoded

from examples.walk import instance

PACK_DIR = Path(__file__).resolve().parent / 'reductions'
CHECKS = 0


def check(condition, message):
    global CHECKS
    if not condition:
        raise AssertionError(message)
    CHECKS += 1


def call(base, route, data=None, status=200, timeout=60):
    body = encoded(data) if data is not None else None
    request = Request(base + '/api/ebb/' + route, data=body,
                      headers={'Content-Type': 'application/json'})
    try:
        with urlopen(request, timeout=timeout) as response:
            actual, payload = response.status, decode(response.read())
    except HTTPError as response:
        actual, payload = response.code, decode(response.read())
    if actual != status:
        raise RuntimeError(f'{route} 返回 {actual}，预期 {status}：{payload.get("error", "")}')
    return payload


def get(base, route, timeout=30):
    with urlopen(base + '/api/ebb/' + route, timeout=timeout) as response:
        return decode(response.read())


def get_text(base, route, timeout=10):
    with urlopen(base + route, timeout=timeout) as response:
        return response.status, response.read().decode('utf-8')


def load_pack():
    return json.loads((PACK_DIR / 'joint-contention.json').read_text(encoding='utf-8'))


def payload(pack, budget=None):
    """样例包本身就是可直接 POST 的作业（额外的说明字段会被解析层忽略）。"""
    data = dict(pack)
    for key in ('id', 'title', 'story', 'expect'):
        data.pop(key, None)
    if budget is not None:
        data['budget'] = budget
    return data


def evaluation_map(report):
    return {'+'.join(sorted(row['deleted'])) if row['deleted'] else '': row
            for row in report['search']['evaluations']}


def check_landscape(report, pack):
    expect = pack['expect']['landscape']
    rows = evaluation_map(report)
    check(set(rows) == set(expect), f'删除景观应覆盖全部 {len(expect)} 个集合，实际 {sorted(rows)}')
    for label, want in expect.items():
        row = rows[label]
        check(row['passed'] == want['passed'],
              f"删除集 {label or 'FULL'} 的成立性应为 {want['passed']}")
        check(row['delta_ms'] == want['delta_ms'],
              f"删除集 {label or 'FULL'} 窗内差值应为 {want['delta_ms']}，实际 {row['delta_ms']}")
        check(f"{row['keep_before']['result']}@{row['keep_before']['ended']}" == want['keep_before'],
              f"删除集 {label} 旧策略 K 终局应为 {want['keep_before']}")
        check(f"{row['keep_after']['result']}@{row['keep_after']['ended']}" == want['keep_after'],
              f"删除集 {label} 候选 K 终局应为 {want['keep_after']}")
    # 三条证据在最小见证上逐条成立
    witness = report['witness']
    verdict = witness['verdict']
    check(all(verdict['checks'].values()), f"最小见证三条证据应全成立：{verdict['checks']}")
    check(verdict['metric_before_ms'] == 0 and verdict['metric_after_ms'] == 16
          and verdict['delta_ms'] == 16, '最小见证窗内池指标应为 0 / 16 / 差 16')
    check([seg['request'] for seg in verdict['pool_after_segments']] == ['C', 'C'],
          '最小见证候选侧超时后占槽应全部来自前置争抢请求 C 的两次尝试')


def check_reduction_contract(pack, report):
    """缩减只允许删除可选请求；其余录制事实必须逐字段不变。"""
    full = pack['scenario']
    witness_scenario = report['witness']['scenario']
    check(witness_scenario['span'] == full['span'], '缩减不得改变观测窗 span')
    check(witness_scenario['pools'] == full['pools'], '缩减不得改变资源池、槽位与降容窗')
    check(witness_scenario['classes'] == full['classes'], '缩减不得改变请求类、期限与路由')
    full_by_key = {r['key']: r for r in full['requests']}
    kept_keys = [r['key'] for r in witness_scenario['requests']]
    check(kept_keys == ['C', 'K'], f'见证请求应只剩前置争抢 C 与必须保留的 K，实际 {kept_keys}')
    check(set(report['witness']['deleted']) == {'A', 'B'}, '删除集合必须恰为联合对 {A,B}')
    for row in witness_scenario['requests']:
        check(row == full_by_key[row['key']], f'幸存请求 {row["key"]} 的时间、类与耗时必须照旧')
    check('K' not in report['witness']['deleted'], '必须保留的请求 K 绝不能被删除')


def verify_budget_semantics(base, pack):
    # budget=2：根 + 可选序第一个单删 C（C 不成立），预算恰好用尽
    tight = call(base, 'reductions', payload(pack, budget=2), 200)
    check(tight['kind'] == 'ebb-recording-reduction-v1', '缩减报告类型标识')
    check(tight['search']['budget']['probes_used'] == 2
          and tight['search']['budget']['budget_remaining'] == 0
          and tight['search']['status'] == 'budget_truncated', 'budget=2 应恰好执行 2 个配对复演并标记截断')
    check(tight['witness']['deleted'] == [], '小预算下当前最小见证只能是全量根录制')
    check(tight['minimality']['level'] == 'best_effort', '预算截断时不得声称任何极小性')
    frontier = tight['deletion_range']['frontier']
    check(any(item['kind'] in ('pair', 'pair_root') and item['deleted'] == ['A', 'B']
              for item in frontier), '续验前沿必须仍给出未试的 {A,B} 联删范围')
    check(tight['deletion_range']['can_continue'] is True
          and tight['deletion_range']['budget_hint']['to_finish_global'] == 6,
          '8 个集合已查 2 个时，补齐全空间还需 6 个配对预算')

    # budget=7：已按 根/C/A/B/CA/CB/AB 的次序发现联删，但最后的 ABC 证明探针被预算挡住
    seven = call(base, 'reductions', payload(pack, budget=7), 200)
    check(seven['search']['budget']['probes_used'] == 7
          and seven['search']['status'] == 'budget_truncated', 'budget=7 执行 7 个配对')
    check(seven['witness']['deleted'] == ['A', 'B'], '即使预算只到 7，联删 {A,B} 也必须被发现')
    check(seven['minimality']['level'] == 'best_effort', '未查 ABC 前不能证明最小性')

    # budget=8：恰好覆盖全部 8 个删除集合，得到 global 最小性
    full_budget = call(base, 'reductions', payload(pack, budget=8), 200)
    check(full_budget['search']['budget']['probes_used'] == 8
          and full_budget['search']['status'] == 'completed', 'budget=8 应完成全部 8 个配对')
    check(full_budget['minimality']['level'] == 'global'
          and full_budget['minimality']['global_checked'] is True, '8 集合穷尽应给出 global 最小性')
    check(full_budget['witness']['deleted'] == ['A', 'B'], '预算 8 的最小见证为联删 {A,B}')
    print('预算与最小性 · budget=2/7/8 的计数、当前见证、续验前沿与 global 证明均正确')
    return full_budget


def verify_http_main(base, pack):
    report = call(base, 'reductions', payload(pack), 200)
    check(report['kind'] == 'ebb-recording-reduction-v1', 'POST /reductions 返回缩减报告')
    check(report['requirement']['keep'] == 'K' and report['requirement']['pool'] == 'p'
          and report['requirement']['min_delta_ms'] == 12, '报告回显值班员的保留请求、池、窗与差值')
    check_landscape(report, pack)
    check_reduction_contract(pack, report)
    witness = report['witness']
    check(len(witness['scenario_id']) == 64 and len(witness['before_run_id']) == 64
          and len(witness['after_run_id']) == 64, '见证录制与两侧轮次应落盘并给出摘要编号')
    archived = get(base, f"reductions/{report['id']}")
    check(archived['kind'] == report['kind'] and archived['witness']['deleted'] == ['A', 'B'],
          '缩减结论应按内容摘要存档并可经 GET /reductions/{id} 读回')
    catalog = get(base, 'catalog')
    check(any(row['id'] == report['id'] for row in catalog['reductions']), '目录应列出缩减结论')

    # 别名路由与确定性
    alias = call(base, 'reduce', payload(pack, budget=8), 200)
    check(alias['witness']['deleted'] == ['A', 'B'], 'POST /reduce 别名路由应可用')
    again = call(base, 'reductions', payload(pack), 200)
    check(json.dumps(report, sort_keys=True, ensure_ascii=False)
          == json.dumps(again, sort_keys=True, ensure_ascii=False), '同作业两次缩减的 HTTP 报告必须确定一致')

    # 重新收录缩减录制：内容摘要必须与落盘的见证录制一致
    readmitted = call(base, 'scenarios', witness['scenario'], 201)
    check(readmitted['id'] == witness['scenario_id'], '缩减录制重新收录应得到同一内容摘要')

    # 两边重跑：经公开 /runs 用重新收录的录制与原策略各跑一次，轮次摘要与缩减落盘轮次一致
    before_run = call(base, 'runs', {'scenario_id': readmitted['id'], 'policy': pack['before']}, 201)
    after_run = call(base, 'runs', {'scenario_id': readmitted['id'], 'policy': pack['after']}, 201)
    check(before_run['id'] == witness['before_run_id'], '旧策略在缩减录制上重跑应复现同一轮次摘要')
    check(after_run['id'] == witness['after_run_id'], '候选策略在缩减录制上重跑应复现同一轮次摘要')
    k_before = next(r for r in before_run['requests'] if r['key'] == 'K')
    k_after = next(r for r in after_run['requests'] if r['key'] == 'K')
    check(k_before['result'] == 'ok' and k_before['ended'] <= k_before['deadline'],
          f'缩减后 K 在旧策略下须按期成功：{k_before["result"]}@{k_before["ended"]} dl={k_before["deadline"]}')
    check(k_after['result'] != 'ok', f'缩减后 K 在候选下须失败：{k_after["result"]}')
    check(before_run['pools']['p']['after_timeout_ms'] == 0
          and after_run['pools']['p']['after_timeout_ms'] == 16,
          '见证轮次的 p 池全量超时后占槽应为旧 0 / 候选 16（尾段均在事故窗内）')

    comparison = call(base, 'compare', {'before': before_run['id'], 'after': after_run['id']}, 200)
    check(comparison['total_requests'] == 2, '见证对照只含缩减后的 2 个请求')
    changed_k = next(row for row in comparison['changed'] if row['key'] == 'K')
    check(changed_k['before'][0] == 'ok' and changed_k['after'][0] != 'ok',
          '配对对照必须显示 K 的旧成功/候选失败翻转')

    # 请求与池追查可读到因果片段
    k_trace = get(base, f"runs/{after_run['id']}/requests/K")
    check(k_trace['request']['result'] == 'queue_full'
          and any(e['event'] == 'rejected' for e in k_trace['events']),
          'K 的候选轨迹应包含同拍队尾拒绝')
    p_trace = get(base, f"runs/{after_run['id']}/pools/p")
    check(len([h for h in p_trace['holds'] if h['after_timeout_ms'] > 0]) == 2,
          'p 池候选追查应看到 C 两次超时尝试的两条后台占槽')
    print('主流程 · 联合见证、契约不变、重新收录、两边重跑、对照与追查全部通过')
    return report, before_run['id'], after_run['id']


def verify_run_id_mode(base, pack):
    full_id = call(base, 'scenarios', pack['scenario'], 201)['id']
    before = call(base, 'runs', {'scenario_id': full_id, 'policy': pack['before']}, 201)
    after = call(base, 'runs', {'scenario_id': full_id, 'policy': pack['after']}, 201)
    job = {'scenario_id': full_id, 'before_run_id': before['id'], 'after_run_id': after['id'],
           'keep': pack['keep'], 'pool': pack['pool'], 'window': pack['window'],
           'min_delta': pack['min_delta'], 'budget': 64}
    report = call(base, 'reductions', job, 200)
    check(report['witness']['deleted'] == ['A', 'B']
          and report['minimality']['level'] == 'global',
          '选择同一录制的两套已落盘策略（run id 配对）也应得到联合删除最小见证')
    print('策略选择 · run id 配对输入路径通过')


def verify_handoff(base, receiver_dir, before_id, after_id):
    packets = {}
    for side, run_id in (('before', before_id), ('after', after_id)):
        sealed = call(base, 'packets', {'run_id': run_id}, 201)
        packet = get(base, f"packets/{sealed['id']}")
        verified = call(base, 'verify', packet, 200)
        check(verified['verified'] is True and verified['run_id'] == run_id,
              f'{side} 见证交接包应通过独立复算且绑定见证轮次')
        packets[side] = packet

    with instance(receiver_dir / 'receiver.sqlite3') as receiver:
        for side, packet in packets.items():
            restored = call(receiver, 'restore', packet, 201)
            expected_run_id = before_id if side == 'before' else after_id
            check(restored['run_id'] == expected_run_id,
                  f'独立实例恢复 {side} 包后轮次摘要必须一致')
            run = get(receiver, f"runs/{restored['run_id']}")
            k = next(r for r in run['requests'] if r['key'] == 'K')
            if side == 'before':
                check(k['result'] == 'ok', '接收方重跑旧策略时 K 仍按期成功')
            else:
                check(k['result'] != 'ok', '接收方重跑候选策略时 K 仍失败')
        catalog = get(receiver, 'catalog')
        check(len(catalog['scenarios']) == 1 and len(catalog['runs']) == 2
              and len(catalog['packets']) == 2, '接收方应原子接续见证录制、两侧轮次与两个包')
    print('交接 · 两侧见证包独立复算、异实例恢复与两边重跑通过')
    return packets


def verify_errors_and_ui(base, pack):
    good = payload(pack, budget=8)
    call(base, 'reductions', dict(good, keep='MISSING'), 400)
    call(base, 'reductions', dict(good, pool='no-such-pool'), 400)
    call(base, 'reductions', dict(good, window={'start': 32, 'end': 4}), 400)
    call(base, 'reductions', dict(good, window={'start': 0, 'end': 81}), 400)
    call(base, 'reductions', dict(good, min_delta=-1), 400)
    call(base, 'reductions', dict(good, budget=0), 400)
    call(base, 'reductions', dict(good, budget='many'), 400)
    bad_policy = json.loads(json.dumps(pack['before']))
    bad_policy['retries'] = [r for r in bad_policy['retries'] if r['key'] != 'pair']
    call(base, 'reductions', dict(good, before=bad_policy), 400)
    call(base, 'reductions', {'scenario_id': '0' * 64, 'before': pack['before'],
                             'after': pack['after'], 'keep': pack['keep'], 'pool': pack['pool'],
                             'window': pack['window'], 'min_delta': pack['min_delta'],
                             'budget': 8}, 404)

    other = call(base, 'scenarios', {
        'label': '另一份录制', 'span': 10,
        'pools': [{'key': 'p', 'slots': 1, 'windows': []}],
        'classes': [{'key': 'c', 'label': '类', 'deadline': 10, 'route': ['p']}],
        'requests': [{'key': 'k1', 'class': 'c', 'at': 0, 'work': [1]}]}, 201)
    call(base, 'reductions', dict(good, scenario_id=other['id']), 400)
    print('边界 · 未知保留请求/池、非法窗与差值预算、漏类策略、未知录制、异源引用均获拒')

    status, html = get_text(base, '/')
    check(status == 200 and '录制缩减' in html and 'reduction.js' in html
          and 'reduction.css' in html and 'href="#reduction"' in html,
          '首页应包含录制缩减入口与新资源')
    for asset in ('/assets/reduction.js', '/assets/reduction.css'):
        status, body = get_text(base, asset)
        check(status == 200 and len(body) > 50, f'静态资源 {asset} 可读取')
    status, js = get_text(base, '/assets/reduction.js')
    check("api('reductions'" in js and 'reduction-samples' in js,
          '前端缩减模块应调用新接口与样例包接口')
    samples = get(base, 'reduction-samples')
    check({pack['id'] for pack in samples['packs']} == {'joint-contention'},
          '内置联合删除样例包应经同源接口发布')
    print('界面 · 缩减面板、静态资源与内置样例包发布正确')


def main():
    pack = load_pack()
    with tempfile.TemporaryDirectory(prefix='ebb-reduce-walk-') as work:
        workdir = Path(work)
        with instance(workdir / 'reduce.sqlite3') as base:
            status, html = get_text(base, '/')
            check(status == 200 and '退潮' in html, '工作台首页可打开')
            verify_budget_semantics(base, pack)
            report, before_id, after_id = verify_http_main(base, pack)
            verify_run_id_mode(base, pack)
            packets = verify_handoff(base, workdir, before_id, after_id)
            verify_errors_and_ui(base, pack)

            # 交给依赖方的小复现：一份自包含缩减作业/见证包落盘，可离线查看
            bundle = {
                'format': 'ebb-reduction-witness-v1',
                'job': payload(pack),
                'report': {k: v for k, v in report.items() if k != 'witness'} | {
                    'witness': {k: v for k, v in report['witness'].items() if k != 'scenario'} | {
                        'scenario': report['witness']['scenario']}},
                'packets': {side: packet['digest'] for side, packet in packets.items()},
            }
            bundle_path = workdir / 'joint-contention-witness.json'
            bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=1), encoding='utf-8')
            reloaded = json.loads(bundle_path.read_text(encoding='utf-8'))
            check(reloaded['report']['witness']['deleted'] == ['A', 'B']
                  and reloaded['report']['minimality']['level'] == 'global',
                  '落盘的小复现包应自包含作业、最小见证与证明结论')
    print(f'录制缩减工作流全部通过（{CHECKS} 项断言）。')


if __name__ == '__main__':
    main()
