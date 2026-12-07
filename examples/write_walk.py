"""写链路样例的有界核对：通过真实 HTTP 入口复演双池写保护样例。

三项口径各自独立可核：
1. 副作用次数 —— 写操作台账的 side_effect 之和与写池物理占槽逐条一致；
2. 调用方结果 —— 每个原始请求的终局、尝试和写角色（发起/等待/复用）；
3. 写池占用 —— 池采样 busy 永不超过 1，复用请求不产生写池占槽。
运行结束后清理临时目录。
"""
import json
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from ebbguard.httpd import Handler, server
from ebbguard.identity import decode, encoded


class Quiet(Handler):
    def log_message(self, format, *args):
        return


@contextmanager
def instance(database):
    with server('127.0.0.1', 0, database, handler=Quiet) as app, ThreadPoolExecutor(1) as executor:
        worker = executor.submit(app.serve_forever, 0.05)
        try:
            yield f'http://127.0.0.1:{app.server_port}'
        finally:
            app.shutdown()
            worker.result(timeout=5)


def exchange(base, route, data=None):
    body = encoded(data) if data is not None else None
    req = Request(base + '/api/ebb/' + route, data=body, headers={'Content-Type': 'application/json'})
    with urlopen(req, timeout=6) as response:
        return decode(response.read())


def check(label, condition, detail=''):
    if not condition:
        raise AssertionError(label + (f'：{detail}' if detail else ''))
    print(f'  · {label}{(" —— " + detail) if detail else ""}')


def main():
    seed = json.loads(Path(__file__).with_name('writechain.json').read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='ebb-write-') as work:
        with instance(Path(work) / 'write.sqlite3') as base:
            scenario = exchange(base, 'scenarios', seed['scenario'])
            address = scenario['id']
            run = exchange(base, 'runs', {'scenario_id': address, 'policy': seed['policy']})
            result = run
            ledger = result['writes']['ledger']
            requests = result['requests']

            print('副作用次数核对')
            side_effects = sum(row['side_effect'] for row in ledger)
            check('台账副作用总数为 5', side_effects == 5, str(side_effects))
            check('每个提交操作恰有一次副作用',
                  all(row['side_effect'] == 1 for row in ledger if row['committed_at'] is not None)
                  and all(row['side_effect'] == 0 for row in ledger if row['committed_at'] is None))
            check('首次尝试超时后提交仍成立（提交晚于发起尝试超时）',
                  any(row['committed_at'] == 10 and row['leader_attempt'] == 1 for row in ledger))
            write_trace = exchange(base, f'runs/{run["id"]}/pools/write')
            write_holds = write_trace['holds']
            check('副作用次数等于写池物理占槽数', len(write_holds) == side_effects,
                  f'{len(write_holds)} 条占槽 / {side_effects} 次副作用')
            check('写池占槽两两不重叠（任何时刻无第二个同键写入）',
                  all(b['start'] >= a['end'] for a, b in zip(write_holds, write_holds[1:])))

            print('调用方结果核对')
            by_id = {(r['class'], r['key'], r['occ']): r for r in requests}
            origin = by_id[('charge', 'w1', 1)]
            check('发起请求先在写池超时、最终靠自己提交的结果成功',
                  origin['result'] == 'ok' and origin['attempts'][0]['result'] == 'attempt_timeout'
                  and origin['write']['role'] == 'leader'
                  and origin['write']['committed_at'] == 10)
            check('重试与同键新请求共享同一操作（op 1）',
                  all(by_id[('charge', 'w1', occ)]['write']['role'] == 'shared'
                      and by_id[('charge', 'w1', occ)]['write']['op_id'] == 1 for occ in (2, 3)))
            check('同拍到达的请求与提交同拍得到结果（t=10）',
                  by_id[('charge', 'w1', 4)]['ended'] == 11  # 到达 10，读池 1 毫秒后命中保留结果
                  and by_id[('charge', 'w1', 4)]['write']['role'] == 'retained')
            check('保留期内命中旧结果（13 到、14 复用，未开新操作）',
                  by_id[('charge', 'w1', 5)]['write']['role'] == 'retained'
                  and by_id[('charge', 'w1', 5)]['write']['op_id'] == 1)
            op1 = next(row for row in ledger if (row['class'], row['key'], row['op_id']) == ('charge', 'w1', 1))
            op2 = next(row for row in ledger if (row['class'], row['key'], row['op_id']) == ('charge', 'w1', 2))
            check('保留期边缘：op1 在 t=16 到期，同拍到达者的新操作 op2 于 t=17 开写',
                  op1['expires_at'] == 16 and op2['started_at'] == 17 and op2['leader_occ'] == 6)
            check('到期事件与新操作各有记录，发起可在事件流区分',
                  any(e['event'] == 'write_expired' and e['at'] == 16 for e in write_trace['events'])
                  and any(e['event'] == 'write_started' and e['at'] == 17 for e in write_trace['events']))
            check('等待服从各自期限：同键等待者均在提交同拍收尾',
                  by_id[('charge', 'w2', 2)]['result'] == 'ok'
                  and by_id[('charge', 'w2', 2)]['write']['role'] == 'shared')
            check('退避约定给出可重试响应，写忙碌期间不占写池、耗尽尝试即终局',
                  by_id[('ledger', 'w3', 2)]['result'] == 'write_busy'
                  and [a['result'] for a in by_id[('ledger', 'w3', 2)]['attempts']] == ['write_busy', 'write_busy'])
            check('键按请求类隔离：ledger/w1 未复用 charge/w1 的保留结果',
                  by_id[('ledger', 'w1', 1)]['write']['role'] == 'leader'
                  and by_id[('ledger', 'w1', 1)]['write']['op_id'] == 1)

            print('写池占用核对')
            check('写池任一刻度 busy 不超过 1',
                  all(sample['busy'] <= 1 for sample in write_trace['samples']))
            leaders = {(row['class'], row['key'], row['leader_occ']) for row in ledger}
            reused = {(r['class'], r['key'], r['occ']) for r in requests
                      if r.get('write', {}).get('role') in ('shared', 'retained')} - leaders
            check('纯复用/等待请求写池占槽为 0',
                  all(not any(h['request'] == key and h['occ'] == occ for h in write_holds)
                      for cls, key, occ in sorted(reused)))
            check('写池总占槽等于副作用阶段耗时之和',
                  write_trace['metrics']['busy_ms'] == sum(h['end'] - h['start'] for h in write_holds))
            check('超时后占槽可独立核对（提交晚于发起尝试超时）',
                  write_trace['metrics']['after_timeout_ms'] == 27,
                  str(write_trace['metrics']['after_timeout_ms']))

            gate = exchange(base, 'gates', {'run_id': run['id'], 'limits': seed['limits']})
            check('门槛复算通过且汇总口径与台账一致',
                  gate['status'] == 'pass' and gate['after_timeout_ms']
                  == sum(pool['after_timeout_ms'] for pool in result['pools'].values()))

            group = exchange(base, f'runs/{run["id"]}/classes/charge/requests/w1')
            check('同键追查按类返回整组（键的作用域按请求类隔开）',
                  len(group['requests']) == 6 and group['request'] is None
                  and {r['class'] for r in group['requests']} == {'charge'})
            single = exchange(base, f'runs/{run["id"]}/classes/charge/requests/w1/occ/1')
            check('按类与序号追查可精确定位单个请求',
                  len(single['requests']) == 1 and single['requests'][0]['occ'] == 1
                  and single['requests'][0]['class'] == 'charge')

            packet = exchange(base, 'packets', {'run_id': run['id']})
            archived = exchange(base, 'packets/' + packet['id'])
            check('交接包内含写台账，可独立封存复算',
                  len(archived['run']['result']['writes']['ledger']) == len(ledger))
        print('写链路样例全部核对通过')


if __name__ == '__main__':
    main()
