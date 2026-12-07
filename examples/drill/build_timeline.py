"""生成两份反例在基线/缩入口/停重试下的逐拍复核时间线（Markdown）。

用法：python3 -I build_timeline.py > timeline.md
每拍列出 front/dep 的 (slots,busy,waiting) 与该拍事件，
并单独汇总终局、dep 超时后占槽与干预后的差异。
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ebbguard.replay import replay  # noqa: E402

DRAFT = Path(__file__).resolve().parent
T = 7
SCENARIO_FILE = {"a": "scenario_a_retry.json", "b": "scenario_b_ingress.json"}
WATCH = ("queued", "started", "completed_stage", "rejected",
         "attempt_ended", "retry_scheduled", "request_ended")


def load(name):
    return json.loads((DRAFT / name).read_text(encoding="utf-8"))


def sample_at(result, pool, tick):
    rows = result["samples"][pool]
    last = rows[0]
    for row in rows:
        if row["at"] <= tick:
            last = row
        else:
            break
    return f"{last['slots']}/{last['busy']}/{last['waiting']}"


def event_line(event):
    who = event.get("request", "")
    a = event.get("attempt")
    label = event["event"]
    if label == "started":
        label = f"start→{event['finish']}"
    elif label == "attempt_ended":
        label = f"attempt_end:{event['result']}"
    elif label == "request_ended":
        label = f"REQ_END:{event['result']}"
    suffix = f"a{a} {event.get('pool', '')}".rstrip() if a else event.get("pool", "")
    return f"{who} {label} {suffix}".rstrip()


def main():
    out = []
    for tag, title in (("a", "反例甲 · 应收重试"), ("b", "反例乙 · 应收入口")):
        scenario = load(SCENARIO_FILE[tag])
        policies = load("policies.json")
        out.append(f"## {title}（干预拍 T={T}）\n")
        for kind, ptag in (("基线", "baseline"), ("缩入口", "shrink"), ("停重试", "stop")):
            result = replay(scenario, policies[f"{ptag}_{tag}"])
            out.append(f"### {kind}：{policies[f'{ptag}_{tag}']['label']}\n")
            out.append("| t | front s/b/w | dep s/b/w | 事件 |")
            out.append("| - | - | - | - |")
            by_tick = defaultdict(list)
            for event in result["events"]:
                if event["event"] in WATCH:
                    by_tick[event["at"]].append(event_line(event))
            end = min(result["end"], 32)
            for tick in range(0, end + 1):
                lines = "<br>".join(by_tick.get(tick, []))
                mark = " **◀干预**" if tick == T else ""
                out.append(f"| {tick}{mark} | {sample_at(result,'front',tick)} "
                           f"| {sample_at(result,'dep',tick)} | {lines} |")
            dep_at = sum(h["after_timeout_ms"] for h in result["holds"] if h["pool"] == "dep")
            out.append(f"\n终局计数 `{json.dumps(result['counts'], ensure_ascii=False)}`，"
                       f"dep 超时后占槽合计 **{dep_at}** 槽位毫秒。\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
