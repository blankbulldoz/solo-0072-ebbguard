"""通过本机 HTTP 入口演练一套值守操作，运行后清理临时目录。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ebbguard.httpd import Handler, server
from ebbguard.identity import decode, digest, encoded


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


def exchange(base, route, data=None, status=200):
    body = encoded(data) if data is not None else None
    req = Request(base + '/api/ebb/' + route, data=body, headers={'Content-Type': 'application/json'})
    try:
        with urlopen(req, timeout=6) as response:
            actual, payload = response.status, decode(response.read())
    except HTTPError as response:
        actual, payload = response.code, decode(response.read())
    if actual != status:
        raise RuntimeError(f'{route} 返回 {actual}，预期 {status}：{payload.get("error", "")}')
    return payload


def boundary_run(base):
    scenario = {
        'label': '同拍交割与关闭容量', 'span': 8,
        'pools': [{'key':'p','slots':1,'windows':[{'start':3,'end':5,'slots':0}]}],
        'classes': [{'key':'active','label':'交互请求','deadline':3,'route':['p'],'commit_stage':0},
                    {'key':'idle','label':'空样本类','deadline':4,'route':['p'],'commit_stage':0}],
        'requests': [{'key':'arrive','class':'active','at':3,'work':[1]},
                     {'key':'complete','class':'active','at':0,'work':[3]}],
    }
    address = exchange(base, 'scenarios', scenario, 201)['id']
    policy = {'label':'同拍对照', 'queues':[{'key':'p','waiting':1}], 'retries':[
        {'key':'active','limit':1,'timeout':3,'backoff':1,'retain_ms':0,'duplicate':'wait'},
        {'key':'idle','limit':1,'timeout':3,'backoff':1,'retain_ms':0,'duplicate':'wait'}]}
    run = exchange(base,'runs',{'scenario_id':address,'policy':policy},201)
    assert [(r['key'],r['result'],r['ended']) for r in run['requests']] == [
        ('complete','ok',3), ('arrive','ok',6)]
    trace = exchange(base, f'runs/{run["id"]}/pools/p')
    assert [(row['at'],row['slots'],row['busy'],row['waiting']) for row in trace['samples']] == [
        (0,1,1,0),(3,0,0,1),(5,1,1,0),(6,1,0,0)]
    gate = {'run_id':run['id'], 'limits':{'timely':[{'key':'active','min_bps':10000},
                           {'key':'idle','min_bps':0}], 'max_after_timeout_ms':0}}
    assert exchange(base,'gates',gate)['status'] == 'unknown'
    return run['id']


def main():
    with TemporaryDirectory(prefix='ebb-walk-') as work:
        path = Path(work)
        with instance(path / 'source.sqlite3') as base:
            with urlopen(base, timeout=6) as result:
                assert '服务过载演练' in result.read().decode()
            seed = exchange(base, 'sample')
            scenario = exchange(base, 'scenarios', seed['scenario'], 201)
            address = scenario['id']
            shuffled = deepcopy(seed['scenario'])
            shuffled['requests'].reverse()
            assert exchange(base, 'scenarios', shuffled, 201)['id'] == address
            shuffled['requests'][0]['class'] = 'other'
            exchange(base, 'scenarios', shuffled, 400)
            print('收录 · 原始录制规范化一致，未知请求类获拒')

            demand = exchange(base, f'scenarios/{address}/demand')
            assert sum(r['arrivals'] for r in demand) == 12
            exchange(base, f'scenarios/{"0"*64}/demand', status=404)
            print('原始负载 · 12 个请求，未知录制获拒')

            capacity = exchange(base, f'scenarios/{address}/capacity')
            assert capacity[1]['segments'][1] == {'start':5,'end':13,'slots':0}
            exchange(base, f'scenarios/{"0"*64}/capacity', status=404)
            print('有效容量 · index 在 [5,13) 降至零槽位')

            results = {kind: exchange(base, 'runs', {'scenario_id':address,'policy':seed[kind]}, 201)
                       for kind in ('before','after')}
            before, after = (results[kind]['id'] for kind in ('before','after'))
            assert results['before']['counts']['lookup']['ok'] == 2
            assert results['after']['counts']['lookup']['ok'] == 3
            bad = deepcopy(seed['after'])
            bad['retries'].pop()
            exchange(base, 'runs', {'scenario_id':address,'policy':bad}, 400)
            print('复演 · 交互请求及时成功由 2 增至 3；缺失类规则获拒')

            request = exchange(base, f'runs/{before}/requests/r-long')
            assert request['request']['result'] == 'attempt_timeout'
            hold = next(row for row in request['holds'] if row['pool'] == 'index' and row['attempt'] == 1)
            assert (hold['after_timeout_ms'], hold['end']) == (7, 13)
            exchange(base, f'runs/{before}/requests/missing', status=404)
            print('请求追查 · r-long 第一次尝试超时后仍占 7 槽位毫秒')

            pool = exchange(base, f'runs/{before}/pools/index')
            assert any(row['slots'] == 0 and row['busy'] == 2 for row in pool['samples'])
            exchange(base, f'runs/{before}/pools/missing', status=404)
            alternate = boundary_run(base)
            print('资源追查 · 降为零时仍有在途占槽；同拍完成、容量与空样本分支经独立输入核对')

            comparison = exchange(base, 'compare', {'before':before, 'after':after})
            assert comparison['total_requests'] == 12 and comparison['pool_delta']['index']['after_timeout_ms'] == -12
            exchange(base, 'compare', {'before':before, 'after':alternate}, 400)
            print('策略对照 · 同录制共有 12 个请求，依赖池超时后占槽减少 12，异源获拒')

            assert exchange(base, 'gates', {'run_id':before,'limits':seed['limits']})['status'] == 'fail'
            assert exchange(base, 'gates', {'run_id':after,'limits':seed['limits']})['status'] == 'pass'
            incomplete = dict(seed['limits'], timely=seed['limits']['timely'][:1])
            exchange(base, 'gates', {'run_id':after,'limits':incomplete}, 400)
            print('放行门槛 · 当前未通过、候选通过，门槛遗漏请求类获拒')

            archived = exchange(base, 'packets', {'run_id':after}, 201)
            assert exchange(base, 'packets', {'run_id':after}, 201) == archived
            exchange(base, 'packets', {'run_id':'0'*64}, 404)
            packet = exchange(base, 'packets/' + archived['id'])
            print('交接包 · 同轮封存稳定，未知轮次获拒')

        with instance(path / 'receiver.sqlite3') as base:
            received = exchange(base, 'verify', packet)
            assert received['verified'] and received['run_id'] == after
            forged = deepcopy(packet)
            forged['run']['result']['holds'][0]['end'] += 1
            exchange(base, 'verify', forged, 400)
            forged['digest'] = digest({k: v for k, v in forged.items() if k != 'digest'})
            exchange(base, 'verify', forged, 400)
            print('独立复算 · 独立实例确认原始结果，重新计算外层摘要的错误结果仍获拒')

            exchange(base, 'restore', forged, 400)
            assert exchange(base, 'catalog') == {'scenarios':[], 'runs':[], 'packets':[]}
            restore = exchange(base, 'restore', packet, 201)
            assert restore == {'scenario_id':address, 'run_id':after, 'packet_id':archived['id']}
        with instance(path / 'receiver.sqlite3') as reopened:
            assert exchange(reopened, f'runs/{after}') == results['after']
            assert exchange(reopened, 'packets/' + archived['id']) == packet
            print('交接接续 · 无效包未写入，正确包重启后仍可读取并追查')


if __name__ == '__main__':
    main()
