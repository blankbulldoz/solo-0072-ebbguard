import {api} from './client.js';
import {byId, node, table} from './dom.js';

const LEVEL_TEXT = {
  global: '全局基数最小 · 已穷尽全部删除集合',
  inclusion: '包含极小 · 见证的全部再删子集均不成立',
  single: '1-极小 · 再删任意一个保留请求都不成立',
  best_effort: '预算内当前最小 · 尚无极小性证明',
  none: '预算内未找到见证',
};
const KIND_TEXT = {
  single: '单删', pair: '联删', pair_root: '根上联删', chunk: '成块删', subset: '枚举子集',
};

let lastReport = null;

function meta(text, error = false) {
  const el = byId('red-meta');
  el.textContent = text;
  el.dataset.error = String(error);
}

function badge(text, state) {
  return node('span', text, 'red-badge' + (state ? ' ' + state : ''));
}

function metric(caption, value, state) {
  const el = node('div', undefined, 'red-metric');
  el.append(node('small', caption), node('strong', String(value), state || ''));
  return el;
}

function download(filename, text) {
  const url = URL.createObjectURL(new Blob([text], {type: 'application/json;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function fillFields(job) {
  byId('red-keep').value = job.keep ?? '';
  byId('red-pool').value = job.pool ?? '';
  byId('red-win-start').value = job.window?.start ?? 4;
  byId('red-win-end').value = job.window?.end ?? 32;
  byId('red-min-delta').value = job.min_delta ?? 0;
  byId('red-budget').value = job.budget ?? 256;
}

async function refreshRunSelects() {
  const data = await api('catalog');
  for (const [id, placeholder] of [['red-before-run', '使用 JSON 内 before'], ['red-after-run', '使用 JSON 内 after']]) {
    const select = byId(id);
    const previous = select.value;
    select.replaceChildren(new Option(placeholder, ''),
      ...data.runs.map(run => new Option(run.label + ' · ' + run.id.slice(0, 8), run.id)));
    if ([...select.options].some(option => option.value === previous)) select.value = previous;
  }
}

async function loadJointPack() {
  meta('正在读取内置联合删除校验例…');
  const samples = await api('reduction-samples');
  const pack = samples.packs.find(item => item.id === 'joint-contention') || samples.packs[0];
  if (!pack) throw new Error('没有内置录制缩减样例包');
  const job = {
    label: pack.label, scenario: pack.scenario, before: pack.before, after: pack.after,
    keep: pack.keep, pool: pack.pool, window: pack.window,
    min_delta: pack.min_delta, budget: pack.budget,
  };
  byId('red-job-text').value = JSON.stringify(job, null, 2);
  fillFields(job);
  byId('red-before-run').value = '';
  byId('red-after-run').value = '';
  await refreshRunSelects();
  meta('已载入联合删除例：前置争抢 C 必须保留，单删 A/B 皆失败、联删 A+B 成立。可直接运行。');
}

function readJob() {
  const beforeRun = byId('red-before-run').value;
  const afterRun = byId('red-after-run').value;
  const params = {
    keep: byId('red-keep').value.trim(),
    pool: byId('red-pool').value.trim(),
    window: {
      start: Number(byId('red-win-start').value),
      end: Number(byId('red-win-end').value),
    },
    min_delta: Number(byId('red-min-delta').value),
    budget: Number(byId('red-budget').value || 256),
  };
  if (!params.keep || !params.pool) throw new Error('请填写必须保留的请求编号与资源池编号。');
  if (!Number.isInteger(params.window.start) || !Number.isInteger(params.window.end)
      || params.window.start >= params.window.end) {
    throw new Error('事故窗须为整数半开区间且起点小于终点。');
  }
  if (!Number.isInteger(params.min_delta) || params.min_delta < 0) throw new Error('池差值下限须为非负整数。');
  if (!Number.isInteger(params.budget) || params.budget < 1) throw new Error('配对复演预算须为正整数。');
  if (beforeRun && afterRun) {
    return api('runs/' + beforeRun).then(before => api('runs/' + afterRun).then(after => ({
      scenario_id: before.scenario_id,
      before_run_id: beforeRun,
      after_run_id: afterRun,
      ...params,
    })));
  }
  let job;
  try {
    job = JSON.parse(byId('red-job-text').value);
  } catch {
    throw new Error('缩减作业 JSON 格式有误；或改用目录中的两轮策略配对。');
  }
  return { ...job, ...params };
}

function renderError(message) {
  const out = byId('red-out');
  out.replaceChildren(node('div', message, 'red-error'));
  meta('缩减未完成：' + message, true);
}

function renderBanner(report) {
  const witness = report.witness;
  const level = report.minimality.level;
  const state = level === 'global' || level === 'inclusion' || level === 'single'
    ? 'ok' : level === 'none' ? 'bad' : 'warn';
  const banner = node('div', undefined, 'red-banner ' + state);
  const head = node('div', undefined, 'red-banner-head');
  head.append(node('h3', witness ? '当前最小见证已找到' : '预算内未找到见证'),
    badge(LEVEL_TEXT[level] || level, state));
  banner.append(head, node('p', report.minimality.claim, 'red-claim'));
  if (witness) {
    const chips = node('div', undefined, 'red-chip-row');
    for (const key of witness.deleted) chips.append(badge('删除 · ' + key, 'del'));
    for (const key of witness.retained) chips.append(badge('保留 · ' + key, 'keep'));
    banner.append(chips);
    const ids = node('div', undefined, 'red-ids mono');
    ids.textContent = `录制 ${witness.scenario_id.slice(0, 12)}… · 旧轮次 ${witness.before_run_id.slice(0, 12)}… · 候选轮次 ${witness.after_run_id.slice(0, 12)}…`;
    banner.append(ids);
    const actions = node('div', undefined, 'red-actions');
    const openPair = node('button', '在对照面板打开两侧轮次', 'secondary tiny');
    openPair.type = 'button';
    openPair.addEventListener('click', () => {
      window.dispatchEvent(new CustomEvent('ebb:open-pair', {
        detail: { before: witness.before_run_id, after: witness.after_run_id },
      }));
      document.getElementById('compare-form')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
    const dlReport = node('button', '下载缩减报告 JSON', 'secondary tiny');
    dlReport.type = 'button';
    dlReport.addEventListener('click', () => download('ebb-reduction-' + report.id.slice(0, 12) + '.json',
      JSON.stringify(report, null, 2)));
    const dlScenario = node('button', '下载小复现录制 JSON', 'secondary tiny');
    dlScenario.type = 'button';
    dlScenario.addEventListener('click', () => download('ebb-witness-scenario.json',
      JSON.stringify(witness.scenario, null, 2)));
    actions.append(openPair, dlReport, dlScenario);
    banner.append(actions);
  }
  return banner;
}

function renderMetrics(report) {
  const witness = report.witness;
  const verdict = witness?.verdict;
  const budget = report.search.budget;
  const grid = node('div', undefined, 'red-metrics');
  grid.append(
    metric('全量根录制窗内差值', `${report.root.delta_ms} ms（下限 ${report.requirement.min_delta_ms}）`,
      report.root.passed ? 'up' : 'down'),
    metric('见证窗内差值（候选−旧）', verdict ? `${verdict.delta_ms} ms` : '—',
      verdict?.passed ? 'up' : 'down'),
    metric('见证 · 旧策略窗内超时后占槽', verdict ? verdict.metric_before_ms + ' ms' : '—'),
    metric('见证 · 候选窗内超时后占槽', verdict ? verdict.metric_after_ms + ' ms' : '—'),
    metric('配对预算用量', `${budget.probes_used}/${budget.requested} 集合 · ${budget.paired_replays} 次复演`,
      report.search.status === 'completed' ? 'up' : 'warn'),
    metric('删除空间覆盖', `${report.search.evaluated_sets}/${report.search.space_size} 集合`),
  );
  return grid;
}

function renderLandscape(report) {
  const rows = report.search.evaluations.map(item => [
    item.deleted.length ? item.deleted.join(' + ') : '（全量）',
    item.passed ? '成立' : '不成立',
    item.delta_ms + ' / ' + item.min_delta_ms,
    `${item.keep_before.result}@${item.keep_before.ended}${item.keep_before.on_time ? ' 按期' : ''}`,
    `${item.keep_after.result}@${item.keep_after.ended}`,
    item.failed_checks.map(name => ({
      keep_before_on_time: '旧K未按期', keep_after_failed: '候选K成功', pool_delta_meets: '差值不足',
    }[name] || name)).join('、') || '—',
  ]);
  const wrap = node('div', undefined, 'red-block');
  wrap.append(node('h3', `已查删除景观 · ${rows.length} 个配对集合`),
    table(['删除集合', '证据', '窗内差值/下限', '旧策略 K', '候选策略 K', '未过条件'], rows));
  return wrap;
}

function renderFrontier(report) {
  const range = report.deletion_range;
  const block = node('div', undefined, 'red-block');
  block.append(node('h3', '仍能继续验证的删除范围'));
  const hint = range.budget_hint;
  const parts = [`合法可删可选请求 ${range.universe_size} 个（${range.universe.join(', ')}；K 不可删）`];
  if (hint.to_finish_single) parts.push(`补齐当前见证的单删证明还需 ${hint.to_finish_single} 个配对`);
  if (hint.to_finish_inclusion != null) parts.push(`补齐包含极小枚举还需 ${hint.to_finish_inclusion} 个配对`);
  if (hint.to_finish_global != null) parts.push(`穷尽全空间证明全局最小还需 ${hint.to_finish_global} 个配对`);
  block.append(node('p', parts.join('；') + '。', 'red-range-note'));
  if (range.frontier.length) {
    const rows = range.frontier.slice(0, 12).map(item => [
      KIND_TEXT[item.kind] || item.kind,
      item.deleted.length ? item.deleted.join(' + ') : '（空）',
      item.hint,
    ]);
    block.append(table(['下一实验类型', '建议删除集合', '说明'], rows));
    if (range.frontier_total > range.frontier.length) {
      block.append(node('p', `前沿共 ${range.frontier_total} 个未查集合，面板仅列出前 ${range.frontier.length} 个；加大 budget 重跑即可继续推进。`, 'red-range-note'));
    }
  } else {
    block.append(node('p', '删除空间已全部查清，没有剩余验证范围。', 'empty'));
  }
  return block;
}

function renderWitnessScenario(report) {
  if (!report.witness) return null;
  const details = document.createElement('details');
  details.className = 'pair-detail red-scenario-details';
  details.append(node('summary', '最小见证的缩减录制 JSON（可直接 POST /api/ebb/scenarios 重新收录）'));
  const pre = document.createElement('pre');
  pre.className = 'red-json';
  pre.textContent = JSON.stringify(report.witness.scenario, null, 2);
  details.append(pre);
  return details;
}

function render(report) {
  lastReport = report;
  const out = byId('red-out');
  out.replaceChildren(renderBanner(report), renderMetrics(report),
    renderLandscape(report), renderFrontier(report));
  const scenarioDetails = renderWitnessScenario(report);
  if (scenarioDetails) out.append(scenarioDetails);
}

async function submit(event) {
  event.preventDefault();
  const button = byId('red-submit');
  button.disabled = true;
  try {
    const job = await readJob();
    const report = await api('reductions', job);
    render(report);
    await refreshRunSelects();
    const witness = report.witness;
    meta(witness
      ? `缩减完成 · 当前最小见证删除 ${witness.deleted_count} 个请求、保留 ${witness.retained_count} 个；证明层级 ${report.minimality.level}；用 ${report.search.budget.probes_used} 个配对。`
      : '预算内未找到满足三条证据的删除集合，可加大预算或核对阈值。');
  } catch (error) {
    renderError(error.message);
  } finally {
    button.disabled = false;
  }
}

byId('reduction-form').addEventListener('submit', submit);
byId('red-load-joint').addEventListener('click', () => {
  loadJointPack().catch(error => renderError(error.message));
});
refreshRunSelects().catch(error => meta('目录轮次读取失败：' + error.message, true));
