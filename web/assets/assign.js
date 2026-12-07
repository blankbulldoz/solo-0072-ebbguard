import {byId, details, node, table} from './dom.js';
import {outcomes} from './comparison.js';

const reasons = {assigned: '已分配', no_contact: '无触点', capacity_full: '小组名额已用满'};

export const exampleSegments = [
  {key:'index-early', label:'依赖池降容早段', start:5, end:13, pool:'index', capacity:2, pinned:true},
  {key:'index-late', label:'依赖池降容晚段', start:10, end:20, pool:'index', capacity:2, pinned:false},
];

function resultText(row) {
  return `${outcomes[row] ?? row}`;
}

function contactText(contact) {
  const queued = contact.queued.map(row => `排队 ${row.at}–${row.until} · ${row.pool} 尝试 ${row.attempt}.${row.stage}`);
  const slots = contact.slots.map(row => `占槽 ${row.start}–${row.end} · ${row.pool} 尝试 ${row.attempt}.${row.stage}`);
  return `${contact.run === 'before' ? '前' : '后'} · ${[...queued, ...slots].join('；')}`;
}

function requestDetails(row) {
  const lines = [];
  for (const contact of row.contacts) {
    lines.push(node('p', `${contact.segment} · ${contactText(contact)}`, 'mono'));
  }
  if (row.touchpoints) {
    const points = [
      ...row.touchpoints.queue.map(row => `${row.run === 'before' ? '前' : '后'} 排队 ${row.at}–${row.until} · ${row.pool}`),
      ...row.touchpoints.slots.map(row => `${row.run === 'before' ? '前' : '后'} 占槽 ${row.start}–${row.end} · ${row.pool}`),
    ];
    lines.push(node('p', points.length ? '任一轮的触点：' + points.join('；') : '两轮均未排过队也未占过槽。'));
  }
  return lines;
}

export function showAssignments(data) {
  const summary = node('div', undefined, 'metric-pair');
  const stats = [
    ['回退请求', data.summary.regressions],
    ['已分配', data.summary.assigned],
    ['无触点', data.summary.no_contact],
    ['名额不足', data.summary.capacity_full],
    ['置顶小组已接', data.summary.pinned_assigned],
  ];
  for (const [caption, value] of stats) {
    const metric = node('div', undefined, 'metric');
    metric.append(node('small', caption), node('strong', String(value)));
    summary.append(metric);
  }
  const segmentRows = data.segments.map(s => [s.key + (s.pinned ? ' · 置顶' : ''), s.label,
    `${s.start}–${s.end}`, s.pool, s.assigned + '/' + s.capacity, s.after_timeout_ms,
    s.after_timeout_ms_by_run.before + ' / ' + s.after_timeout_ms_by_run.after]);
  const mergedMetric = node('div', undefined, 'metric-pair');
  for (const [caption, value] of [
    ['合并覆盖超时后槽位毫秒', data.merged.after_timeout_ms],
    ['前轮', data.merged.after_timeout_ms_by_run.before],
    ['后轮', data.merged.after_timeout_ms_by_run.after],
  ]) {
    const metric = node('div', undefined, 'metric');
    metric.append(node('small', caption), node('strong', String(value)));
    mergedMetric.append(metric);
  }
  const windowRows = Object.entries(data.merged.window_ms_by_pool)
    .map(([pool, ms]) => [pool, ms]);
  const requestRows = data.requests.map(row => [row.key, row.class,
    resultText(row.before_result) + ' → ' + resultText(row.after_result),
    row.segment ?? '—', reasons[row.reason]]);
  const detail = (data.requests ?? []).map(row => {
    const item = node('details', undefined, 'pair-detail');
    item.append(node('summary', `${row.key} · ${reasons[row.reason]}${row.segment ? ' · ' + row.segment : ''}`));
    item.append(node('p', `前轮终结 ${row.before_ended} ms / 后轮终结 ${row.after_ended} ms`, 'mono'));
    item.append(...requestDetails(row));
    return item;
  });
  byId('assignments').replaceChildren(...(data.requests.length ? [] : [node('p', '两轮之间没有从成功变失败的回退请求。', 'empty')]),
    summary,
    table(['片段','名称','时间窗','资源池','已接/名额','片段超时后毫秒','前 / 后'], segmentRows),
    node('h3', '片段合并覆盖'),
    mergedMetric,
    table(['资源池','合并窗口毫秒'], windowRows),
    details('逐请求分配 · ' + data.requests.length, table(['请求','请求类','结果变化','片段','处理'], requestRows)),
    ...detail);
}
