import {byId, details, node, table} from './dom.js';
import {outcomes} from './comparison.js';

const events = {arrival:'原始到达', attempt:'开始尝试', queued:'进入等待', dequeued:'撤出等待',
  started:'占用槽位', completed_stage:'释放槽位', rejected:'超过等待上限', attempt_ended:'尝试终结',
  request_ended:'请求终结', retry_scheduled:'安排重试', capacity:'容量变化',
  write_started:'副作用开始', write_shared:'共享在途写操作', write_busy:'写忙碌可重试',
  write_committed:'副作用提交', write_reused:'复用写结果', write_expired:'保留结果过期',
  write_aborted:'写操作作废'};

function eventDetails(row) {
  if ('result' in row) return outcomes[row.result] ?? row.result;
  if ('due' in row) return '下一次 ' + row.due + ' ms';
  if ('finish' in row) return '计划释放 ' + row.finish + ' ms';
  if ('slots' in row) return `容量 ${row.slots} · 正在占用 ${row.busy}`;
  if (row.detached) return '尝试已终结，此时释放后台工作';
  if (row.event === 'write_committed')
    return `操作 ${row.op_class}/${row.op}#${row.op_id} · 提交 ${row.commit_at} · 保留至 ${row.expires_at}`;
  if (row.event === 'write_reused') return `复用操作 #${row.op_id} · 提交于 ${row.commit_at}`;
  if (row.event === 'write_shared') return `等待操作 #${row.op_id}（发起于第 ${row.leader_occ} 次到达）`;
  if (row.event === 'write_expired') return `操作 #${row.op_id} 于 ${row.expires_at} 到期`;
  if ('op_id' in row) return `操作 ${row.op_class}/${row.op}#${row.op_id}`;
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

const roles = {leader:'发起并提交', shared:'等待共享', retained:'保留期复用'};

function writeLedger(runId, data) {
  const block = node('div', undefined, 'write-ledger');
  const summary = data.writes.summary;
  block.append(node('h3', '同键写操作台账'),
    node('p', `副作用 ${summary.side_effects} 次 · 等待共享 ${summary.shared_waits} 次 · `
      + `保留期复用 ${summary.retained_reuses} 次 · 写池 ${summary.write_pools.join('、')}`, 'tag'));
  block.append(table(
    ['请求类','键','操作','发起到达','开写','提交','保留至','等待到达','复用'],
    data.writes.ledger.map(row => [
      row.class, row.key, '#' + row.op_id, '第 ' + row.leader_occ + ' 次',
      row.started_at, row.committed_at, row.expires_at,
      row.waiter_occ.length ? row.waiter_occ.map(o => '第' + o + '次').join('、') : null,
      row.reused.length ? row.reused.map(r => `第${r.occ}次·${r.mode === 'shared' ? '共享' : '保留'}`).join('、') : null])));
  return block;
}

export function showTrace(data, run) {
  const trace = byId('trace');
  const name = node('div', undefined, 'trace-lead');
  const req = data.request;
  name.append(node('h3', req ? req.key + ' · ' + outcomes[req.result] : data.key + ' · 资源池'));
  name.append(node('p', req ? `到达 ${req.at} ms / 调用方期限 ${req.deadline} ms / 终结 ${req.ended} ms`
    : `总占槽 ${data.metrics.busy_ms} / 超时后占槽 ${data.metrics.after_timeout_ms} 槽位毫秒`));
  trace.replaceChildren(name);
  if (run && run.writes && run.writes.ledger.length) trace.append(writeLedger(run.id, run));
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
