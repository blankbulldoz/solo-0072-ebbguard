import {byId, details, node, table} from './dom.js';

export const outcomes = {ok: '按期完成', deadline: '调用方期限已到', attempt_timeout: '单次尝试超时',
  queue_full: '队列拒绝', quota_expired: '等待共享额度至失效'};
export const verdicts = {pass: '通过', fail: '未通过', unknown: '证据不足'};

function totalOK(counts) {
  return Object.values(counts).reduce((total, row) => total + (row.ok ?? 0), 0);
}

function signed(value) { return (value > 0 ? '+' : '') + value; }

function metric(caption, text, direction) {
  const el = node('div', undefined, 'metric');
  el.append(node('small', caption), node('strong', text, direction));
  return el;
}

export function showComparison(data) {
  const oldOK = totalOK(data.classes_before);
  const newOK = totalOK(data.classes_after);
  const timeoutDelta = Object.values(data.pool_delta).reduce((total, row) => total + row.after_timeout_ms, 0);
  const summary = node('div', undefined, 'metric-pair');
  summary.append(metric('原始请求', data.total_requests), metric('按期完成 · 前 → 后', oldOK + ' → ' + newOK,
    newOK > oldOK ? 'up' : newOK < oldOK ? 'down' : ''),
    metric('超时后占槽变化 · 槽位毫秒', signed(timeoutDelta), timeoutDelta < 0 ? 'up' : timeoutDelta > 0 ? 'down' : ''));
  const classes = Object.entries(data.classes_before).map(([key, before]) => [key,
    Object.values(before).reduce((a,b) => a + b, 0), before.ok ?? 0, data.classes_after[key].ok ?? 0]);
  const pools = Object.entries(data.pool_delta).map(([key, row]) => [key, signed(row.busy_ms), signed(row.after_timeout_ms)]);
  const transitions = data.changed.map(row => [row.key, row.class, describe(row.before), describe(row.after)]);
  byId('comparison').replaceChildren(summary, table(['请求类','样本数','原策略及时','候选策略及时'], classes),
    details('资源池占槽变化', table(['资源池','总占槽变化','超时后占槽变化'], pools)),
    details('请求结果变化 · ' + transitions.length, table(['请求','请求类','对照前','对照后'], transitions)));
}

function describe([result, at, count]) { return `${outcomes[result]} · ${at} ms · ${count} 次`; }

export function showGate(data) {
  const status = node('p', verdicts[data.status] + ' · 超时后占槽 ' + data.after_timeout_ms + ' / ' + data.max_after_timeout_ms, 'outcome');
  status.dataset.state = data.status;
  const rows = data.classes.map(row => [row.key, row.ok + '/' + row.total, (row.min_bps / 100).toFixed(2) + '%', verdicts[row.status]]);
  byId('gates-out').replaceChildren(status, table(['请求类','按期/总量','及时率下限','结果'], rows));
}
