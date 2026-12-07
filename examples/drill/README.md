# 双池干预演练包

配合 `oncall_decision.md` 使用。两份录制与 `examples/frontdoor.json` 的录制格式
完全一致，可直接贴入退潮工作台的「录制」编辑框，或经 `POST /api/ebb/scenarios` 收录。

## 文件

- `scenario_a_retry.json`：反例甲。dep 长工 + 后台重试潮，干预拍 T=7 应**停一轮重试**。
- `scenario_b_ingress.json`：反例乙。在途短工 + 干预后新到达潮，T=7 应**缩入口等待**。
- `policies.json`：每份录制对应基线、缩入口（front waiting 4→1）、停重试（limit 2→1）三策略。
- `verify_drill.py`：用真实复演引擎断言干预前缀一致、干预拍快照相同、两场景动作排序相反。
- `build_timeline.py`：生成逐拍时间线 `timeline.md`（池 s/b/w 与关键事件）。
- `timeline.md`：已生成的手工复核时间线。
- `oncall_decision.md`：值班判断、证据清单、恢复判据与整场复演的误判清单。

## 复算

```bash
python3 -I examples/drill/verify_drill.py
python3 -I examples/drill/build_timeline.py > examples/drill/timeline.md
python3 -m compileall -q ebbguard examples
python3 -m examples.walk
```

两份录制在 T=7 的池快照均为 front `2/2/0`、dep `3/0/2`，累计终局均为 2 个 bg `ok`、
失败率 0%；T 之后的分叉完全由在途工作长度与重试/新到达去向决定。
