import {byId, node, table} from './dom.js';
import {outcomes} from './comparison.js';

const events = {arrival:'原始到达', attempt:'开始尝试', queued:'进入等待', dequeued:'撤出等待',
  started:'占用槽位', completed_stage:'释放槽位', rejected:'超过等待上限', attempt_ended:'尝试终结',
  request_ended:'请求终结', retry_scheduled:'安排重试', capacity:'容量变化',
  borrow_denied:'保留槽借用被拒'};

const denyReasons = {
  borrow_duration: '超出单次借用时长上限',
  protected_wait_risk: '下一拍保护额外等待超限',
};

const lanes = {'reserve-p': '保护占保留槽', common: '普通容量', 'reserve-borrow': '借用保留槽'};

function eventDetails(row) {
  if (row.event === 'borrow_denied') {
    if (row.reason === 'borrow_duration') {
      return `${denyReasons.borrow_duration}：任务阶段 ${row.duration} ms > 上限 ${row.limit_ms} ms`;
    }
    return `${denyReasons.protected_wait_risk}：风险 ${row.risk_ms} ms > 上限 ${row.limit_ms} ms`
      + `（下一拍 ${row.next_tick} ms，计划释放 ${row.finish} ms）`;
  }
  if (row.borrow) {
    const b = row.borrow;
    let text = `借用保留槽 ${b.duration} ms · 下一拍额外等待风险 ${b.risk_ms} ms`;
    if (b.max_extra_wait_ms != null) text += ` · 风险上限 ${b.max_extra_wait_ms} ms`;
    if (b.max_borrow_ms != null) text += ` · 单次时长上限 ${b.max_borrow_ms} ms`;
    return text;
  }
  if ('result' in row) return outcomes[row.result];
  if ('due' in row) return '下一次 ' + row.due + ' ms';
  if ('finish' in row) {
    const lane = lanes[row.lane];
    return '计划释放 ' + row.finish + ' ms' + (lane ? ` · ${lane} · 有效配额 ${row.quota}` : '');
  }
  if ('slots' in row) return `容量 ${row.slots} · 正在占用 ${row.busy}`;
  if (row.detached) return '尝试已终结，此时释放后台工作';
  return '—';
}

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
  if (!req && data.reservation && data.reservation.quota_configured != null) {
    const r = data.reservation;
    const denied = Object.entries(r.borrows_denied || {})
      .map(([reason, count]) => `${denyReasons[reason] || reason} ×${count}`).join('；');
    name.append(node('p', `保留配额 ${r.quota_configured}（按当前容量封顶，最低生效 ${r.quota_effective_min}）`
      + ` · 保护分派 ${r.protected_starts} · 普通容量分派 ${r.common_starts}`
      + ` · 借用授予 ${r.borrows_granted} · 借用拒绝：${denied || '无'}`));
  }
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
  if (!req) {
    const guarded = data.samples.some(s => 'protected_waiting' in s);
    const headings = ['起始刻度','可分派槽位','正在占用','等待'];
    const rows = data.samples.map(s => [s.at, s.slots, s.busy, s.waiting,
      ...(guarded ? [s.protected_waiting, s.normal_waiting, s.reserved, s.borrowed] : [])]);
    if (guarded) headings.push('保护等待','普通等待','有效保留','借用中');
    trace.append(table(headings, rows));
  }
  trace.append(table(['时刻','动作','请求','尝试 / 阶段','资源池','依据'], data.events.map(e => [e.at, events[e.event] || e.event,
    e.request, e.attempt === undefined ? null : `${e.attempt} / ${e.stage}`, e.pool, eventDetails(e)])));
}
