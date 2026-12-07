"""演练负载验证：用真实复演引擎核对两份反例与两个干预动作。

用法：python3 -I verify_drill.py
所有结论直接来自 ebbguard.replay.replay 的事件、池样本与占槽记录。
干预拍统一为 T=7；T 前两个静态干预策略与基线逐事件一致，
等价于“干预只影响 T 之后的入队/未执行重试，已排队与已开工尝试按原合同走”。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ebbguard.replay import replay  # noqa: E402

DRAFT = Path(__file__).resolve().parent
T = 7


def load(name):
    return json.loads((DRAFT / name).read_text(encoding="utf-8"))


SCENARIO_FILE = {"a": "scenario_a_retry.json", "b": "scenario_b_ingress.json"}


def run_all(tag):
    scenario = load(SCENARIO_FILE[tag])
    policies = load("policies.json")
    return scenario, {k: replay(scenario, policies[f"{k}_{tag}"])
                      for k in ("baseline", "shrink", "stop")}


def pool_snapshot(result, tick):
    out = {}
    for name, rows in result["samples"].items():
        last = next(r for r in rows if r["at"] <= tick)
        out[name] = (last["slots"], last["busy"], last["waiting"])
    return out


def ended_by(result, tick):
    return sorted((e["request"], e["result"]) for e in result["events"]
                  if e["event"] == "request_ended" and e["at"] <= tick)


def prefix(result, tick):
    return [e for e in result["events"] if e["at"] <= tick]


def dep_at(result):
    return sum(h["after_timeout_ms"] for h in result["holds"] if h["pool"] == "dep")


def hp_rows(result):
    return {r["key"]: r["result"] for r in result["requests"] if r["class"] == "hp"}


def main():
    results = dict(run_all("a")[1])
    results_b_scn, b = run_all("b")
    results.update({k + "_b": v for k, v in b.items()})
    a = {k: results[k] for k in ("baseline", "shrink", "stop")}
    b = {k: results[k + "_b"] for k in ("baseline", "shrink", "stop")}
    ok = True

    def check(title, cond, detail=""):
        nonlocal ok
        ok = ok and cond
        print(f"[{'PASS' if cond else 'FAIL'}] {title} {detail}")

    for tag, group in (("甲", a), ("乙", b)):
        check(f"{tag}: 缩入口在 T 前与基线逐事件一致",
              prefix(group["shrink"], T - 1) == prefix(group["baseline"], T - 1))
        check(f"{tag}: 停重试在 T 前与基线逐事件一致",
              prefix(group["stop"], T - 1) == prefix(group["baseline"], T - 1))
        check(f"{tag}: 三策略在 T 的池快照一致",
              len({json.dumps(pool_snapshot(v, T), sort_keys=True) for v in group.values()}) == 1,
              str(pool_snapshot(group["baseline"], T)))
        check(f"{tag}: 三策略在 T 的累计终局一致",
              len({json.dumps(ended_by(v, T)) for v in group.values()}) == 1,
              f"{len(ended_by(group['baseline'], T))} 个终局")

    check("甲乙干预拍池快照相同",
          pool_snapshot(a["baseline"], T) == pool_snapshot(b["baseline"], T),
          str(pool_snapshot(a["baseline"], T)))
    check("甲乙干预拍累计失败率/终局相同",
          ended_by(a["baseline"], T) == ended_by(b["baseline"], T))

    print("\n--- 反例甲：dep 长跑 + bg 重试潮 ---")
    for k, v in a.items():
        print(f"{k:9s} hp={hp_rows(v)} dep_after_timeout={dep_at(v)} counts={v['counts']}")
    check("甲: 停重试后 hp 成功数 >= 缩入口",
          sum(x == "ok" for x in hp_rows(a["stop"]).values()) >=
          sum(x == "ok" for x in hp_rows(a["shrink"]).values()))
    check("甲: 停重试的 dep 超时后占槽严格低于缩入口",
          dep_at(a["stop"]) < dep_at(a["shrink"]),
          f"stop={dep_at(a['stop'])} shrink={dep_at(a['shrink'])}")

    print("\n--- 反例乙：在途短工 + 干预后新到达潮 ---")
    for k, v in b.items():
        print(f"{k:9s} hp={hp_rows(v)} dep_after_timeout={dep_at(v)} counts={v['counts']}")
    check("乙: 两动作都不损伤已收 hp",
          sum(x == "ok" for x in hp_rows(b["shrink"]).values()) >=
          sum(x == "ok" for x in hp_rows(b["baseline"]).values()) and
          sum(x == "ok" for x in hp_rows(b["stop"]).values()) >=
          sum(x == "ok" for x in hp_rows(b["baseline"]).values()))
    check("乙: 缩入口的 dep 超时后占槽严格低于停重试",
          dep_at(b["shrink"]) < dep_at(b["stop"]),
          f"shrink={dep_at(b['shrink'])} stop={dep_at(b['stop'])}")

    print("\n" + ("全部通过" if ok else "存在失败项"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
