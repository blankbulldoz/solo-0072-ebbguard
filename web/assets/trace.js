import {byId, node, table} from './dom.js';
import {outcomes} from './comparison.js';

const events = {arrival:'原始到达', attempt:'开始尝试', queued:'进入等待', dequeued:'撤出等待',
  started:'占用槽位', completed_stage:'释放槽位', rejected:'超过等待上限', attempt_ended:'尝试终结',
  request_ended:'请求终结', retry_scheduled:'安排重试', capacity:'容量变化',
  quota_refill:'额度补给', quota_waiting:'等待共享额度', quota_granted:'授予共享额度',
  quota_expired:'额度申请失效'};

function eventDetails(row) {
  if ('result' in row) return outcomes[row.result];
  if ('rule' in row) return `规则 ${row.rule} · 余量 ${row.balance}`;
  if (row.event === 'quota_refill') return `补 ${row.amount} · 余量 ${row.balance}`;
  if (row.event === 'quota_waiting') return `退避结束 ${row.ready_at} ms · 最迟等到 ${row.wait_expires_at} ms`;
  if (row.event === 'quota_expired') return `${expiryReasons[row.reason] ?? row.reason} · ${row.ready_at}–${row.expired_at} ms`;
  if ('due' in row) return '下一次 ' + row.due + ' ms';
  if ('finish' in row) return '计划释放 ' + row.finish + ' ms';
  if ('slots' in row) return `容量 ${row.slots} · 正在占用 ${row.busy}`;
  if (row.detached) return '尝试已终结，此时释放后台工作';
  return '—';
}

const expiryReasons = {caller_deadline:'调用方期限同拍失效', max_wait:'超过退避后等待上限'};

function track(hold, basis) {
  const lane = node('div', undefined, 'lane');
  const track = node('div', undefined, 'lane-track');
  const left = (hold.start - basis.start) * 100 / basis.span;
  const stop = (hold.end - basis.start) * 100 / basis.span;
  const liveEnd = stop - hold.after_timeout_ms * 100 / basis.span;
  const bar = node('span', undefined, 'bar');
  bar.style.left = left + '%';
  bar.style.width = (liveEnd - left) + '%';
  track.append(bar);
  if (hold.after_timeout_ms) {
    const after = node('span', undefined, 'bar after');
    after.style.left = liveEnd + '%';
    after.style.width = (stop - liveEnd) + '%';
    track.append(after);
  }
  track.title = `${hold.start}–${hold.end} ms，超时后 ${hold.after_timeout_ms} ms`;
  lane.append(node('span', `${hold.pool} / ${hold.attempt}.${hold.stage}`), track);
  return lane;
}

export function showTrace(data) {
  const trace = byId('trace');
  const name = node('div', undefined, 'trace-lead');
  const req = data.request;
  name.append(node('h3', req ? req.key + ' · ' + outcomes[req.result] : data.key + ' · 资源池'));
  name.append(node('p', req ? `到达 ${req.at} ms / 调用方期限 ${req.deadline} ms / 终结 ${req.ended} ms`
    : `总占槽 ${data.metrics.busy_ms} / 超时后占槽 ${data.metrics.after_timeout_ms} 槽位毫秒`));
  trace.replaceChildren(name);
  if (req && data.holds.length) {
    const start = req.at;
    const end = Math.max(req.deadline, ...data.holds.map(hold => hold.end));
    const axis = node('div', undefined, 'axis');
    axis.append(node('span', `${start} ms`), node('span', `${end} ms`));
    const legend = node('div', undefined, 'legend');
    legend.append(node('span', '尝试仍有效'), node('span', '超时后占槽'));
    trace.append(axis, ...data.holds.map(hold => track(hold, {start, span: end - start})), legend);
  }
  if (!req) trace.append(table(['起始刻度','可分派槽位','正在占用','等待'], data.samples.map(s => [s.at,s.slots,s.busy,s.waiting])));
  trace.append(table(['时刻','动作','请求','尝试 / 阶段','资源池','依据'], data.events.map(e => [e.at, events[e.event],
    e.request, e.attempt === undefined ? null : `${e.attempt} / ${e.stage}`, e.pool, eventDetails(e)])));
}
