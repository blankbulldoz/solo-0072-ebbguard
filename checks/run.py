"""可重复运行的发布前检查入口。

    python3 -m checks.run

三组证据：

1. 手算反例：同拍完成、超时、降容、重试的最小输入，预期是逐拍手推的常量，
   独立模型与产品复演都必须吻合。
2. 跨边界扫描：固定种子生成的小录制，让完成、期限、容量边界、队列到期和
   退避落点彼此相邻或同拍；独立模型与产品复演逐事件对照。
3. 故障注入自证：把已知错误规则注入独立模型（手算输入与扫描输入各跑一遍），
   确认前两组检查确实会失败，从而证明它们能区分这些错误。

报告末段写明三组证据为何互补，以及仍可能漏掉哪类错误。
"""
import sys

try:  # 支持 `python3 -m checks.run` 与直接运行脚本两种方式
    from .hand_cases import CASES, compare_signatures
    from .spec_model import KNOWN_FAULTS, Model
    from .sweep import differences, make_input, replay_both
except ImportError:  # pragma: no cover - 直接执行脚本时的回退
    from hand_cases import CASES, compare_signatures
    from spec_model import KNOWN_FAULTS, Model
    from sweep import differences, make_input, replay_both

# 每类注入故障应由哪组证据负责拒绝。
FAULT_WITNESS = {
    'deadline_first': '手算：完成与请求期限同拍',
    'attempt_timeout_first': '手算：完成与单次尝试期限同拍',
    'release_on_timeout': '手算：超时后后台仍占槽',
    'keep_stale': '手算：队列到期尝试不得再占槽',
    'dispatch_before_capacity': '手算：降零同拍停派新阶段',
    'retry_at_deadline': '手算：退避落在期限不开新尝试',
}


def _normalized(case):
    from ebbguard.policies import normalize_policy
    from ebbguard.scenarios import normalize_scenario
    scenario = normalize_scenario(case['scenario'])
    return scenario, normalize_policy(case['policy'], scenario)


def hand_checks():
    """手算常量同时接受独立模型与产品复演。"""
    from ebbguard.replay import replay

    rows = []
    for name, case in CASES.items():
        scenario, rules = _normalized(case)
        model = Model(scenario, rules)
        model.run()
        product_result = replay(scenario, rules)
        model_problems = compare_signatures(case['expect'], model.result())
        product_problems = compare_signatures(case['expect'], product_result)
        problems = [f'独立模型：{item}' for item in model_problems]
        problems += [f'产品复演：{item}' for item in product_problems]
        rows.append({'case': name, 'ok': not problems, 'problems': problems})
    return rows


def sweep_checks(count=400):
    rows = []
    for seed in range(count):
        raw, policy = make_input(seed)
        _, _, model_result, product_result = replay_both(raw, policy)
        problems = differences(model_result, product_result)
        rows.append({'seed': seed, 'ok': not problems, 'problems': problems})
    return rows


def _sweep_self_verifies(seed, fault):
    """故障注入自证只对照独立模型的正确结果，不读产品复演。

    这样即使产品代码被改坏，自证仍能独立说明“这组断言能区分该故障”。
    输入仍需经过公开规范化层，以得到与产品相同的规范录制与策略。
    """
    raw, policy = make_input(seed)
    scenario, rules, model_result, _ = replay_both(raw, policy, product=False)
    faulty = Model(scenario, rules, faults={fault})
    faulty.run()
    return bool(differences(faulty.result(), model_result))


def fault_checks(sweep_count=400):
    """返回每个故障被手算与扫描各自拒绝的次数。"""
    caught = {fault: {'hand': [], 'sweep': []} for fault in KNOWN_FAULTS}
    for name, case in CASES.items():
        scenario, rules = _normalized(case)
        for fault in KNOWN_FAULTS:
            faulty = Model(scenario, rules, faults={fault})
            faulty.run()
            if compare_signatures(case['expect'], faulty.result()):
                caught[fault]['hand'].append(name)
    for fault in KNOWN_FAULTS:
        caught[fault]['sweep'] = [seed for seed in range(sweep_count)
                                  if _sweep_self_verifies(seed, fault)]
    return caught


def same_outcome_witness():
    """逻辑终局相同的两类错误，仍必须在事件或占槽上被区分。

    对两份“终局很可能相同”的手算输入，分别注入提前释放槽与到期尝试再占槽，
    要求每个故障至少有一份输入同时满足：逻辑终局与正确模型一致，但占槽或
    逐拍采样可区分。基线取独立模型的正确结果而非产品复演，因此即使产品代码
    被改坏也能自证“成功数相同仍可被区分”这一性质。
    """
    cases = ('same_outcome_different_slot_accounting', 'same_outcome_stale_queue_slot')
    rows = []
    for fault in ('release_on_timeout', 'keep_stale'):
        evidence = []
        for name in cases:
            scenario, rules = _normalized(CASES[name])
            baseline = Model(scenario, rules)
            baseline.run()
            good = baseline.result()
            faulty = Model(scenario, rules, faults={fault})
            faulty.run()
            faulty_result = faulty.result()
            same_counts = ([(r['key'], r['result'], r['ended']) for r in faulty_result['requests']]
                           == [(r['key'], r['result'], r['ended']) for r in good['requests']])
            slot_differs = (faulty_result['holds'] != good['holds']
                            or faulty_result['samples'] != good['samples']
                            or faulty_result['pools'] != good['pools'])
            evidence.append({'case': name, 'same_counts': same_counts,
                             'slot_differs': slot_differs})
        rows.append({'fault': fault,
                     'ok': any(row['same_counts'] and row['slot_differs'] for row in evidence),
                     'evidence': evidence})
    return rows


def main(sweep_count=400):
    hand = hand_checks()
    sweep = sweep_checks(sweep_count)
    faults = fault_checks(sweep_count)
    same_outcome = same_outcome_witness()

    failures = []
    for row in hand:
        if not row['ok']:
            failures.append(f'手算 {row["case"]}：{row["problems"]}')
    for row in sweep:
        if not row['ok']:
            failures.append(f'扫描 seed={row["seed"]}：{row["problems"]}')
    for row in same_outcome:
        if not row['ok']:
            failures.append(f'终局相同见证 {row["fault"]} 缺一份同时满足的输入：{row["evidence"]}')
    for fault, witness in FAULT_WITNESS.items():
        if not faults[fault]['hand']:
            failures.append(f'故障 {fault} 未被任何手算证据拒绝（应由 {witness} 负责）')
        if not faults[fault]['sweep']:
            failures.append(f'故障 {fault} 未被任何扫描输入拒绝')

    print(f'手算反例：{sum(r["ok"] for r in hand)}/{len(hand)} 通过'
          '（独立模型与产品复演各按公开文字核对同一组常量）')
    print(f'跨边界扫描：{sum(r["ok"] for r in sweep)}/{len(sweep)} 通过'
          '（逻辑终局、事件先后、逐拍采样、占槽片段、随后去向逐项比较）')
    print('同终局区分：')
    for row in same_outcome:
        state = '通过' if row['ok'] else '失败'
        detail = '，'.join(f'{item["case"]}: 终局相同={item["same_counts"]} '
                          f'占槽可区分={item["slot_differs"]}' for item in row['evidence'])
        print(f'  {row["fault"]}: {state}（{detail}）')
    print('故障注入自证：')
    for fault in sorted(faults):
        hand_hits = len(faults[fault]['hand'])
        sweep_hits = len(faults[fault]['sweep'])
        witness = FAULT_WITNESS.get(fault, '')
        print(f'  {fault}: 手算 {hand_hits} 组、扫描 {sweep_hits} 个输入拒绝'
              + (f'；指定见证：{witness}' if witness else ''))
    print('\n证据分工：')
    print('  手算反例能精确指出某条规则被读错或写错，但它只覆盖已想到的竞争位置；')
    print('  跨边界扫描覆盖多拍组合与多种边界位置，能发现未预料的相互作用，')
    print('  但它只比较两份实现，若同一句规范被两边读成同一种错误便无法暴露；')
    print('  故障注入证明上述断言确实会失败，而不是空跑。')
    print('可能仍漏掉：同一毫秒内的新竞争类型（如尚未纳入的手工队列上限变化）；')
    print('超出生成器形状（多池同拍逐级降容、超过 14ms 的长链）的组合；')
    print('以及产品与独立模型共同误解规范时的一致错误。')
    if failures:
        print(f'\n失败 {len(failures)} 项：')
        for failure in failures[:20]:
            print(' - ' + failure)
        if len(failures) > 20:
            print(f' …另有 {len(failures) - 20} 项，见上方或复跑该命令获得完整清单')
        return 1
    print('\n全部检查通过。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
