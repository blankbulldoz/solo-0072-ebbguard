import {api, downloadPacket, parseInput, readPacket} from './client.js';
import {exampleSegments, showAssignments} from './assign.js';
import {showComparison, showGate} from './comparison.js';
import {byId, node, selectOptions, table} from './dom.js';
import {showTrace} from './trace.js';

const notice = byId('notice');
const runSelectors = ['before-run','after-run','trace-run','gate-run','packet-run','assign-before','assign-after'];
let traceVersion = 0;
let inputVersion = 0;

function say(text, error = false) {
  notice.textContent = text;
  notice.dataset.error = String(error);
}

function handle(target, event, work) {
  const element = byId(target);
  element.addEventListener(event, async action => {
    action.preventDefault();
    const button = action.submitter ?? (element.tagName === 'BUTTON' ? element : null);
    if (button) button.disabled = true;
    try { await work(); }
    catch (error) { say(error.message, true); }
    finally { if (button) button.disabled = false; }
  });
}

async function catalog() {
  const data = await api('catalog');
  selectOptions(byId('scenario-select'), data.scenarios, '选择录制');
  const runs = data.runs.map(r => ({id:r.id, label:r.label + ' · ' + r.id.slice(0,8)}));
  runSelectors.forEach(id => selectOptions(byId(id), runs, '选择轮次'));
}

function pretty(id, value) { byId(id).value = JSON.stringify(value, null, 2); }

async function fill() {
  const seed = await api('sample');
  pretty('scenario-text', seed.scenario);
  pretty('policy-text', seed.after);
  pretty('gate-text', seed.limits);
  return seed;
}

async function inspectScenario(id) {
  const version = ++inputVersion;
  const panel = byId('scenario-preview');
  if (!id) {
    byId('scenario-caption').textContent = '尚无当前录制';
    panel.replaceChildren(node('p', '请选择录制。', 'empty'));
    return;
  }
  const [scenario, arrivals, capacity] = await Promise.all([
    api('scenarios/' + id), api('scenarios/' + id + '/demand'), api('scenarios/' + id + '/capacity'),
  ]);
  if (version !== inputVersion) return;
  byId('scenario-caption').textContent = scenario.label;
  panel.replaceChildren(node('h3', '原始到达'),
    table(['时刻','请求类','入口池','原始请求数'], arrivals.map(r => [r.at,r.class,r.first_pool,r.arrivals])),
    node('h3', '容量分段'), table(['资源池','起点','终点','槽位'], capacity.flatMap(
      p => p.segments.map(s => [p.key,s.start,s.end,s.slots]))));
}

async function focusRun(id) {
  for (const name of ['trace-run','gate-run','packet-run']) byId(name).value = id;
  await loadTraceRun();
}

async function loadTraceRun() {
  const version = ++traceVersion;
  const id = byId('trace-run').value;
  const run = id ? await api('runs/' + id) : null;
  if (version !== traceVersion) return;
  selectOptions(byId('trace-request'), run ? run.requests.map(r => ({id:r.key,label:r.key})) : [], '选择请求');
  selectOptions(byId('trace-pool'), run ? Object.keys(run.pools).map(key => ({id:key,label:key})) : [], '选择资源池');
  byId('trace-pool').value = '';
  byId('trace-request').value = run ? run.requests[0].key : '';
  await loadTrace('requests');
}

async function loadTrace(kind) {
  const version = ++traceVersion;
  const id = byId('trace-run').value;
  const selection = byId(kind === 'requests' ? 'trace-request' : 'trace-pool').value;
  byId(kind === 'requests' ? 'trace-pool' : 'trace-request').value = '';
  if (!id || !selection) {
    byId('trace').replaceChildren(node('p', '选择请求或资源池以继续。', 'empty'));
    return;
  }
  const result = await api(`runs/${id}/${kind}/${encodeURIComponent(selection)}`);
  if (version === traceVersion) showTrace(result);
}

async function compare() {
  const before = byId('before-run').value;
  const after = byId('after-run').value;
  const result = await api('compare', {before, after});
  showComparison(result);
  for (const name of ['assign-before','assign-after']) {
    if (!byId(name).value) byId(name).value = name === 'assign-before' ? before : after;
  }
  byId('assign-text').value ||= JSON.stringify(exampleSegments, null, 2);
  say('已比较 ' + result.total_requests + ' 个原始请求。');
}

async function assign() {
  const result = await api('assignments', {before:byId('assign-before').value, after:byId('assign-after').value,
    segments:parseInput(byId('assign-text'))});
  showAssignments(result);
  say(`已分配 ${result.summary.assigned} 个回退请求；` +
    `无触点 ${result.summary.no_contact} 个，名额不足 ${result.summary.capacity_full} 个。`);
}

async function demo() {
  say('正在收录样例并复演两种策略…');
  const seed = await fill();
  const scenario = await api('scenarios', seed.scenario);
  const [before, after] = await Promise.all([
    api('runs', {scenario_id:scenario.id,policy:seed.before}),
    api('runs', {scenario_id:scenario.id,policy:seed.after}),
  ]);
  await catalog();
  byId('scenario-select').value = scenario.id;
  byId('before-run').value = before.id;
  byId('after-run').value = after.id;
  byId('assign-before').value = before.id;
  byId('assign-after').value = after.id;
  byId('assign-text').value = JSON.stringify(exampleSegments, null, 2);
  await Promise.all([inspectScenario(scenario.id), focusRun(after.id)]);
  showGate(await api('gates',{run_id: after.id,limits:seed.limits}));
  await compare();
}

handle('demo','click',demo);
handle('load-example','click',async () => { await fill(); say('已填入样例输入，可在下方调整后运行。'); });
handle('assign-example','click',() => {
  byId('assign-text').value = JSON.stringify(exampleSegments, null, 2);
  say('已填入两个交叠的依赖池片段，可调整后分配。');
});
handle('assign-form','submit',assign);
handle('scenario-select','change', () => inspectScenario(byId('scenario-select').value));
handle('compare-form','submit',compare);
handle('trace-run','change',loadTraceRun);
handle('trace-request','change',() => loadTrace('requests'));
handle('trace-pool','change',() => loadTrace('pools'));
handle('scenario-form','submit',async () => {
  const recorded = await api('scenarios',parseInput(byId('scenario-text')));
  await catalog();
  byId('scenario-select').value = recorded.id;
  await inspectScenario(recorded.id);
  byId('scenario-preview').parentElement.open = true;
  say('已收录流量，原始到达和有效容量可以复核。');
});
handle('policy-form','submit',async () => {
  const run = await api('runs',{scenario_id:byId('scenario-select').value,policy:parseInput(byId('policy-text'))});
  await catalog();
  byId('after-run').value = run.id;
  await focusRun(run.id);
  say(`复演完成 · ${run.policy.label} · ${run.requests.length} 个原始请求。`);
});
handle('gate-form','submit',async () => {
  showGate(await api('gates',{run_id:byId('gate-run').value,limits:parseInput(byId('gate-text'))}));
  say('门槛复核完成。');
});
handle('packet-form','submit',async () => {
  const packet = await api('packets',{run_id:byId('packet-run').value});
  await downloadPacket(packet.id);
  byId('packet-out').replaceChildren(node('p', '封存摘要 ' + packet.digest, 'mono'));
  say('交接包已封存，下载已开始。');
});
handle('verify','click',async () => {
  const verified = await api('verify',await readPacket(byId('packet-file')));
  byId('packet-out').replaceChildren(node('p','已复算 · ' + verified.run_id,'mono'));
  say('包内录制、策略和轮次结果均已核对。');
});
handle('restore','click',async () => {
  const restored = await api('restore',await readPacket(byId('packet-file')));
  await catalog();
  byId('scenario-select').value = restored.scenario_id;
  await Promise.all([inspectScenario(restored.scenario_id), focusRun(restored.run_id)]);
  byId('packet-out').replaceChildren(node('p','已接续 · ' + restored.run_id,'mono'));
  say('交接完成，这一轮可直接进入追查及策略对照。');
});

catalog().catch(error => say(error.message,true));
