import {api} from './client.js';
import {byId, node, table} from './dom.js';
import {verdicts} from './comparison.js';

const tierStatusText = {
  safe: '全部通过 · 有证据安全',
  falsified: '已证伪',
  missing_evidence: '缺证 · 空样本',
  unconfirmed: '未确认 · 预算截断',
};
const counterKindText = {
  timely: '及时率门槛',
  after_timeout_slots: '超时后槽位毫秒',
};

let catalogRows = [];
const checked = new Set();
let lastReport = null;

function sayMeta(text, error = false) {
  const meta = byId('tier-run-meta');
  meta.textContent = text;
  meta.dataset.error = String(error);
}

function renderScenarioList() {
  const wrap = byId('tier-scenario-list');
  wrap.replaceChildren();
  if (!catalogRows.length) {
    wrap.append(node('p', '目录中还没有录制；可点上方“载入”按钮一键收录两组验证录制。', 'empty'));
    return;
  }
  for (const row of catalogRows) {
    const label = node('label', undefined, 'tier-check');
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.value = row.id;
    box.checked = checked.has(row.id);
    box.addEventListener('change', () => {
      if (box.checked) checked.add(row.id); else checked.delete(row.id);
    });
    const text = node('span', `${row.label} · ${row.id.slice(0, 8)}`);
    label.append(box, text);
    wrap.append(label);
  }
}

function applyCatalog(data, preserve = true) {
  catalogRows = data.scenarios;
  if (!preserve) checked.clear();
  const known = new Set(catalogRows.map(row => row.id));
  for (const id of [...checked]) if (!known.has(id)) checked.delete(id);
  renderScenarioList();
}

async function refreshCatalog(preserve = true) {
  const data = await api('catalog');
  applyCatalog(data, preserve);
  return data;
}

function readForm() {
  const ids = [...checked];
  if (!ids.length) throw new Error('请至少勾选一份录制。');
  const windowMs = Number(byId('tier-window').value);
  const min = Number(byId('tier-min').value);
  const max = Number(byId('tier-max').value);
  const budgetRaw = byId('tier-budget').value.trim();
  const budget = budgetRaw === '' ? null : Number(budgetRaw);
  let policy, limits;
  try { policy = JSON.parse(byId('tier-policy').value); }
  catch { throw new Error('试算策略 JSON 格式有误。'); }
  try { limits = JSON.parse(byId('tier-limits').value); }
  catch { throw new Error('放行门槛 JSON 格式有误。'); }
  return {scenario_ids: ids, window_ms: windowMs, tier_min: min, tier_max: max,
           max_replays: budget, policy, limits};
}

function badge(text, state) {
  const el = node('span', text, 'tier-badge');
  el.dataset.state = state || '';
  return el;
}

function metric(caption, value, state) {
  const el = node('div', undefined, 'tier-metric');
  el.append(node('small', caption), node('strong', String(value), state || ''));
  return el;
}

function counterexampleTable(examples) {
  const rows = examples.map(example => [
    example.scenario_label || '—',
    counterKindText[example.kind] || example.kind,
    example.message || '—',
  ]);
  return table(['录制', '反例类别', '反例（可核对口径）'], rows);
}

function renderFalsified(report) {
  const section = node('div', undefined, 'tier-block');
  section.append(node('h3', `已证伪档位与反例 · ${report.falsified.length} 档`));
  if (!report.falsified.length) {
    section.append(node('p', '当前已复演范围内没有出现硬性反例的档位。', 'empty'));
    return section;
  }
  for (const item of report.falsified) {
    const card = node('details', undefined, 'tier-counter-card');
    card.open = true;
    const summary = node('summary', undefined, 'tier-counter-summary');
    summary.append(badge(`档位 N=${item.tier}`, 'falsified'),
      node('span', `反例 ${item.counterexamples.length} 条 · 已复演 ${item.evaluated_recordings}/${report.recordings.length} 份录制`));
    card.append(summary, counterexampleTable(item.counterexamples));
    section.append(card);
  }
  return section;
}

function renderUnconfirmed(report) {
  const section = node('div', undefined, 'tier-block');
  section.append(node('h3', '还没确认的范围'));
  const rows = [];
  for (const range of report.unconfirmed_ranges) {
    rows.push([`N=${range.tier_min}–${range.tier_max}`,
      `${range.evaluated_pairs}/${range.total_pairs}`, range.reason]);
  }
  if (report.missing_evidence.length) {
    for (const item of report.missing_evidence) {
      const classes = item.gaps.flatMap(g => g.classes.map(c => `${g.scenario_label}:${c.class}（0 样本）`));
      rows.push([`N=${item.tier}`, '缺证', '空样本类继续算缺证，不能推荐：' + classes.join('；')]);
    }
  }
  if (!rows.length) {
    section.append(node('p', report.search_complete
      ? '整个档位区间的每份录制×档位都已复演，没有未确认范围；空样本缺证已在上方列出。'
      : '没有未确认范围。', 'empty'));
  } else {
    section.append(table(['档位范围', '已复演对', '说明'], rows));
  }
  return section;
}

function renderTierEvidence(report) {
  const section = node('div', undefined, 'tier-block');
  section.append(node('h3', '逐档逐录制证据'));
  for (const tier of report.tiers) {
    const details = node('details', undefined, 'tier-evidence');
    if (tier.status === 'safe' || tier.tier === report.recommendation?.tier) details.open = true;
    const summary = node('summary', undefined, 'tier-evidence-summary');
    summary.append(badge(`N=${tier.tier}`, tier.status),
      node('span', `${tierStatusText[tier.status]} · 录制 ${tier.evaluated_recordings}/${tier.total_recordings}`));
    const body = node('div', undefined, 'tier-evidence-body');
    for (const rec of tier.recordings) {
      const card = node('div', undefined, 'tier-rec-card');
      const head = node('div', undefined, 'tier-rec-head');
      head.append(node('b', rec.scenario_label), badge(verdicts[rec.gate_status] || rec.gate_status, rec.gate_status));
      card.append(head);
      card.append(node('p', `窗数 ${rec.windows} · 放行 ${rec.admitted} · 入口拦截 ${rec.blocked} · 超时后占槽 ${rec.after_timeout_ms}/${rec.max_after_timeout_ms} ms`, 'tier-rec-meta'));
      card.append(table(['请求类', '按期/总量', '及时率下限', '判定'],
        rec.classes.map(c => [c.key, `${c.ok}/${c.total}`, (c.min_bps / 100).toFixed(2) + '%',
          verdicts[c.status] || c.status])));
      if (rec.counterexamples.length) card.append(counterexampleTable(rec.counterexamples));
      if (rec.evidence_gaps.length) {
        card.append(node('p', '缺证类：' + rec.evidence_gaps.map(g => `${g.class}（0 样本）`).join('、'), 'tier-gap'));
      }
      if (rec.blocked_keys.length) {
        const blocked = node('details', undefined, 'tier-blocked-keys');
        blocked.append(node('summary', `被挡原始请求 ${rec.blocked_keys.length} 个（计入分母、不产生尝试）`));
        blocked.append(node('p', rec.blocked_keys.join('、'), 'mono tier-key-list'));
        card.append(blocked);
      }
      body.append(card);
    }
    if (tier.evaluated_recordings < tier.total_recordings) {
      body.append(node('p', `该档尚有 ${tier.total_recordings - tier.evaluated_recordings} 份录制未复演（预算截断）。`, 'tier-gap'));
    }
    details.append(summary, body);
    section.append(details);
  }
  return section;
}

function downloadReport(report) {
  const blob = new Blob([JSON.stringify(report, null, 2)], {type: 'application/json'});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = 'ebb-tier-sweep.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function showSweep(report) {
  lastReport = report;
  const out = byId('tier-out');
  out.replaceChildren();

  const top = node('div', undefined, 'tier-decision');
  if (report.recommendation) {
    const rec = report.recommendation;
    const banner = node('div', undefined, 'tier-banner pass');
    banner.append(node('p', '最高有证据的安全档位', 'eyeline'));
    banner.append(node('strong', `N = ${rec.tier}`, 'tier-rec-n'));
    banner.append(node('p', rec.reason, 'tier-rec-reason'));
    const recList = node('div', undefined, 'tier-rec-list');
    for (const r of rec.recordings) {
      recList.append(node('span', `${r.scenario_label} · ${verdicts[r.gate_status] || r.gate_status} · 占槽 ${r.after_timeout_ms}/${r.max_after_timeout_ms}`, 'tag'));
    }
    banner.append(recList);
    top.append(banner);
  } else {
    const banner = node('div', undefined, 'tier-banner ' + (report.summary.missing_evidence_tiers.length ? 'unknown' : 'fail'));
    banner.append(node('p', '本次没有可推荐的安全档位', 'eyeline'));
    banner.append(node('p', report.search_complete
      ? '整个区间已复演：没有任何档位在全部所选录制上同时通过逐类及时率与占槽门槛；空样本档位按缺证处理。'
      : '预算截断前尚未出现“全部录制通过”的档位；可提高预算或扩大勾选后再试。', 'tier-rec-reason'));
    top.append(banner);
  }

  const flags = node('div', undefined, 'tier-flags');
  flags.append(metric('完整复演', `${report.budget.used}/${report.budget.total_pairs} 对`,
    report.search_complete ? 'up' : ''));
  flags.append(metric('预算上限', report.budget.requested_limit == null ? '全量' : String(report.budget.limit)));
  flags.append(metric('合格档位集合', report.summary.safe_tiers.length ? report.summary.safe_tiers.join(', ') : '无', 'up'));
  const higher = metric('区间内是否还可能有更高档', report.higher_tier_possible ? '可能' : '已排除',
    report.higher_tier_possible ? 'down' : 'up');
  flags.append(higher);
  top.append(flags);
  top.append(node('p', report.range_note, 'tier-range-note'));

  const chips = node('div', undefined, 'tier-chip-row');
  const chipSet = (title, values, cls) => {
    const wrap = node('div', undefined, 'tier-chip-group');
    wrap.append(node('small', title));
    const row = node('div', undefined, 'tier-chips');
    if (!values.length) row.append(node('span', '—', 'empty'));
    for (const value of values) row.append(badge(String(value), cls));
    wrap.append(row);
    return wrap;
  };
  chips.append(chipSet('有证据安全档（可不连续）', report.summary.safe_tiers, 'safe'));
  chips.append(chipSet('已证伪档', report.summary.falsified_tiers, 'falsified'));
  chips.append(chipSet('缺证档', report.summary.missing_evidence_tiers, 'missing_evidence'));
  chips.append(chipSet('未确认档', report.summary.unconfirmed_tiers, 'unconfirmed'));
  top.append(chips);
  out.append(top);

  out.append(renderFalsified(report));
  out.append(renderUnconfirmed(report));
  out.append(renderTierEvidence(report));

  const actions = node('div', undefined, 'inline-actions tier-report-actions');
  const download = node('button', '下载试算报告 JSON', 'secondary');
  download.type = 'button';
  download.addEventListener('click', () => downloadReport(lastReport));
  actions.append(download);
  out.append(actions);
}

async function runSweep() {
  const button = byId('tier-form').querySelector('button[type=submit]');
  button.disabled = true;
  byId('tier-out').replaceChildren(node('p', '正在逐档逐录制完整复演…', 'empty'));
  sayMeta('试算进行中…');
  try {
    const payload = readForm();
    const report = await api('sweeps', payload);
    showSweep(report);
    const rec = report.recommendation ? `最高有证据安全档 N=${report.recommendation.tier}` : '暂无推荐档位';
    sayMeta(`${rec} · 已执行 ${report.budget.used}/${report.budget.total_pairs} 次完整复演`);
  } catch (error) {
    byId('tier-out').replaceChildren(node('p', '试算被拒绝：' + error.message, 'tier-error'));
    sayMeta(error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function loadPack(packId) {
  const button = byId(packId === 'entry-spike' ? 'tier-load-spike' : 'tier-load-down');
  button.disabled = true;
  sayMeta('正在收录验证录制包…');
  try {
    const data = await api('trial-samples');
    const pack = data.packs.find(item => item.id === packId);
    if (!pack) throw new Error('找不到内置试算录制包：' + packId);
    const ids = [];
    for (const scenario of pack.scenarios) {
      const recorded = await api('scenarios', scenario);
      ids.push(recorded.id);
    }
    await refreshCatalog(false);
    checked.clear();
    ids.forEach(id => checked.add(id));
    renderScenarioList();
    byId('tier-window').value = pack.window_ms;
    byId('tier-min').value = pack.tier_min;
    byId('tier-max').value = pack.tier_max;
    byId('tier-budget').value = pack.max_replays == null ? '' : pack.max_replays;
    byId('tier-policy').value = JSON.stringify(pack.policy, null, 2);
    byId('tier-limits').value = JSON.stringify(pack.limits, null, 2);
    document.dispatchEvent(new Event('ebb:catalog-refresh'));
    sayMeta(`已载入「${pack.name}」${ids.length} 份录制，开始试算…`);
    await runSweep();
  } catch (error) {
    byId('tier-out').replaceChildren(node('p', '载入验证组失败：' + error.message, 'tier-error'));
    sayMeta(error.message, true);
  } finally {
    button.disabled = false;
  }
}

function init() {
  document.addEventListener('ebb:catalog', event => applyCatalog(event.detail, true));
  byId('tier-form').addEventListener('submit', event => {
    event.preventDefault();
    runSweep();
  });
  byId('tier-check-all').addEventListener('click', () => {
    catalogRows.forEach(row => checked.add(row.id));
    renderScenarioList();
  });
  byId('tier-check-none').addEventListener('click', () => {
    checked.clear();
    renderScenarioList();
  });
  byId('tier-load-spike').addEventListener('click', () => loadPack('entry-spike'));
  byId('tier-load-down').addEventListener('click', () => loadPack('downstream-degrade'));
  refreshCatalog().catch(error => sayMeta(error.message, true));
  api('sample').then(seed => {
    if (!byId('tier-policy').value) byId('tier-policy').value = JSON.stringify(seed.after, null, 2);
    if (!byId('tier-limits').value) byId('tier-limits').value = JSON.stringify(seed.limits, null, 2);
  }).catch(() => {});
}

init();
