## 反例甲 · 应收重试（干预拍 T=7）

### 基线：基线甲 · 宽入口 + 多重试

| t | front s/b/w | dep s/b/w | 事件 |
| - | - | - | - |
| 0 | 2/1/0 | 3/0/0 | bg1 queued a1 front<br>bg1 start→3 a1 front |
| 1 | 2/2/0 | 3/0/0 | bg2 queued a1 front<br>bg2 start→4 a1 front |
| 2 | 2/2/1 | 3/0/0 | bg3 queued a1 front |
| 3 | 2/2/1 | 3/1/0 | bg1 completed_stage a1 front<br>bg1 queued a1 dep<br>bg4 queued a1 front<br>bg3 start→6 a1 front<br>bg1 start→6 a1 dep |
| 4 | 2/2/0 | 3/2/0 | bg2 completed_stage a1 front<br>bg2 queued a1 dep<br>bg4 start→6 a1 front<br>bg2 start→7 a1 dep |
| 5 | 2/2/0 | 3/2/0 |  |
| 6 | 2/1/0 | 0/1/2 | bg1 completed_stage a1 dep<br>bg1 attempt_end:ok a1<br>bg1 REQ_END:ok<br>bg3 completed_stage a1 front<br>bg3 queued a1 dep<br>bg4 completed_stage a1 front<br>bg4 queued a1 dep<br>hp1 queued a1 front<br>hp1 start→8 a1 front |
| 7 **◀干预** | 2/2/0 | 0/0/2 | bg2 completed_stage a1 dep<br>bg2 attempt_end:ok a1<br>bg2 REQ_END:ok<br>hp2 queued a1 front<br>hp2 start→9 a1 front |
| 8 | 2/2/0 | 0/0/3 | hp1 completed_stage a1 front<br>hp1 queued a1 dep<br>hp3 queued a1 front<br>hp3 start→10 a1 front |
| 9 | 2/1/0 | 0/0/4 | hp2 completed_stage a1 front<br>hp2 queued a1 dep |
| 10 | 2/0/0 | 0/0/4 | hp3 completed_stage a1 front<br>hp3 queued a1 dep<br>bg3 attempt_end:attempt_timeout a1<br>bg3 retry_scheduled a1 |
| 11 | 2/1/0 | 0/0/3 | bg4 attempt_end:attempt_timeout a1<br>bg4 retry_scheduled a1<br>bg3 queued a2 front<br>bg3 start→14 a2 front |
| 12 | 2/2/0 | 0/0/3 | bg4 queued a2 front<br>bg4 start→14 a2 front |
| 13 | 2/2/0 | 3/3/0 | hp1 start→15 a1 dep<br>hp2 start→15 a1 dep<br>hp3 start→15 a1 dep |
| 14 | 2/0/0 | 3/3/2 | bg3 completed_stage a2 front<br>bg3 queued a2 dep<br>bg4 completed_stage a2 front<br>bg4 queued a2 dep |
| 15 | 2/0/0 | 3/2/0 | hp1 completed_stage a1 dep<br>hp1 attempt_end:ok a1<br>hp1 REQ_END:ok<br>hp2 completed_stage a1 dep<br>hp2 attempt_end:ok a1<br>hp2 REQ_END:ok<br>hp3 completed_stage a1 dep<br>hp3 attempt_end:ok a1<br>hp3 REQ_END:ok<br>bg3 start→27 a2 dep<br>bg4 start→26 a2 dep |
| 16 | 2/0/0 | 3/2/0 |  |
| 17 | 2/0/0 | 3/2/0 |  |
| 18 | 2/0/0 | 3/2/0 |  |
| 19 | 2/0/0 | 3/2/0 | bg3 attempt_end:attempt_timeout a2<br>bg3 REQ_END:attempt_timeout |
| 20 | 2/0/0 | 3/2/0 | bg4 attempt_end:attempt_timeout a2<br>bg4 REQ_END:attempt_timeout |
| 21 | 2/0/0 | 3/2/0 |  |
| 22 | 2/0/0 | 3/2/0 |  |
| 23 | 2/0/0 | 3/2/0 |  |
| 24 | 2/0/0 | 3/2/0 |  |
| 25 | 2/0/0 | 3/2/0 |  |
| 26 | 2/0/0 | 3/1/0 | bg4 completed_stage a2 dep |
| 27 | 2/0/0 | 3/0/0 | bg3 completed_stage a2 dep |
| 28 | 2/0/0 | 3/0/0 |  |
| 29 | 2/0/0 | 3/0/0 |  |
| 30 | 2/0/0 | 3/0/0 |  |
| 31 | 2/0/0 | 3/0/0 |  |
| 32 | 2/0/0 | 3/0/0 |  |

终局计数 `{"hp": {"ok": 3}, "bg": {"ok": 2, "attempt_timeout": 2}}`，dep 超时后占槽合计 **14** 槽位毫秒。

### 缩入口：干预甲-缩入口 · front waiting 4→1

| t | front s/b/w | dep s/b/w | 事件 |
| - | - | - | - |
| 0 | 2/1/0 | 3/0/0 | bg1 queued a1 front<br>bg1 start→3 a1 front |
| 1 | 2/2/0 | 3/0/0 | bg2 queued a1 front<br>bg2 start→4 a1 front |
| 2 | 2/2/1 | 3/0/0 | bg3 queued a1 front |
| 3 | 2/2/1 | 3/1/0 | bg1 completed_stage a1 front<br>bg1 queued a1 dep<br>bg4 queued a1 front<br>bg3 start→6 a1 front<br>bg1 start→6 a1 dep |
| 4 | 2/2/0 | 3/2/0 | bg2 completed_stage a1 front<br>bg2 queued a1 dep<br>bg4 start→6 a1 front<br>bg2 start→7 a1 dep |
| 5 | 2/2/0 | 3/2/0 |  |
| 6 | 2/1/0 | 0/1/2 | bg1 completed_stage a1 dep<br>bg1 attempt_end:ok a1<br>bg1 REQ_END:ok<br>bg3 completed_stage a1 front<br>bg3 queued a1 dep<br>bg4 completed_stage a1 front<br>bg4 queued a1 dep<br>hp1 queued a1 front<br>hp1 start→8 a1 front |
| 7 **◀干预** | 2/2/0 | 0/0/2 | bg2 completed_stage a1 dep<br>bg2 attempt_end:ok a1<br>bg2 REQ_END:ok<br>hp2 queued a1 front<br>hp2 start→9 a1 front |
| 8 | 2/2/0 | 0/0/3 | hp1 completed_stage a1 front<br>hp1 queued a1 dep<br>hp3 queued a1 front<br>hp3 start→10 a1 front |
| 9 | 2/1/0 | 0/0/4 | hp2 completed_stage a1 front<br>hp2 queued a1 dep |
| 10 | 2/0/0 | 0/0/4 | hp3 completed_stage a1 front<br>hp3 queued a1 dep<br>bg3 attempt_end:attempt_timeout a1<br>bg3 retry_scheduled a1 |
| 11 | 2/1/0 | 0/0/3 | bg4 attempt_end:attempt_timeout a1<br>bg4 retry_scheduled a1<br>bg3 queued a2 front<br>bg3 start→14 a2 front |
| 12 | 2/2/0 | 0/0/3 | bg4 queued a2 front<br>bg4 start→14 a2 front |
| 13 | 2/2/0 | 3/3/0 | hp1 start→15 a1 dep<br>hp2 start→15 a1 dep<br>hp3 start→15 a1 dep |
| 14 | 2/0/0 | 3/3/2 | bg3 completed_stage a2 front<br>bg3 queued a2 dep<br>bg4 completed_stage a2 front<br>bg4 queued a2 dep |
| 15 | 2/0/0 | 3/2/0 | hp1 completed_stage a1 dep<br>hp1 attempt_end:ok a1<br>hp1 REQ_END:ok<br>hp2 completed_stage a1 dep<br>hp2 attempt_end:ok a1<br>hp2 REQ_END:ok<br>hp3 completed_stage a1 dep<br>hp3 attempt_end:ok a1<br>hp3 REQ_END:ok<br>bg3 start→27 a2 dep<br>bg4 start→26 a2 dep |
| 16 | 2/0/0 | 3/2/0 |  |
| 17 | 2/0/0 | 3/2/0 |  |
| 18 | 2/0/0 | 3/2/0 |  |
| 19 | 2/0/0 | 3/2/0 | bg3 attempt_end:attempt_timeout a2<br>bg3 REQ_END:attempt_timeout |
| 20 | 2/0/0 | 3/2/0 | bg4 attempt_end:attempt_timeout a2<br>bg4 REQ_END:attempt_timeout |
| 21 | 2/0/0 | 3/2/0 |  |
| 22 | 2/0/0 | 3/2/0 |  |
| 23 | 2/0/0 | 3/2/0 |  |
| 24 | 2/0/0 | 3/2/0 |  |
| 25 | 2/0/0 | 3/2/0 |  |
| 26 | 2/0/0 | 3/1/0 | bg4 completed_stage a2 dep |
| 27 | 2/0/0 | 3/0/0 | bg3 completed_stage a2 dep |
| 28 | 2/0/0 | 3/0/0 |  |
| 29 | 2/0/0 | 3/0/0 |  |
| 30 | 2/0/0 | 3/0/0 |  |
| 31 | 2/0/0 | 3/0/0 |  |
| 32 | 2/0/0 | 3/0/0 |  |

终局计数 `{"hp": {"ok": 3}, "bg": {"ok": 2, "attempt_timeout": 2}}`，dep 超时后占槽合计 **14** 槽位毫秒。

### 停重试：干预甲-停重试 · 两类 limit 2→1

| t | front s/b/w | dep s/b/w | 事件 |
| - | - | - | - |
| 0 | 2/1/0 | 3/0/0 | bg1 queued a1 front<br>bg1 start→3 a1 front |
| 1 | 2/2/0 | 3/0/0 | bg2 queued a1 front<br>bg2 start→4 a1 front |
| 2 | 2/2/1 | 3/0/0 | bg3 queued a1 front |
| 3 | 2/2/1 | 3/1/0 | bg1 completed_stage a1 front<br>bg1 queued a1 dep<br>bg4 queued a1 front<br>bg3 start→6 a1 front<br>bg1 start→6 a1 dep |
| 4 | 2/2/0 | 3/2/0 | bg2 completed_stage a1 front<br>bg2 queued a1 dep<br>bg4 start→6 a1 front<br>bg2 start→7 a1 dep |
| 5 | 2/2/0 | 3/2/0 |  |
| 6 | 2/1/0 | 0/1/2 | bg1 completed_stage a1 dep<br>bg1 attempt_end:ok a1<br>bg1 REQ_END:ok<br>bg3 completed_stage a1 front<br>bg3 queued a1 dep<br>bg4 completed_stage a1 front<br>bg4 queued a1 dep<br>hp1 queued a1 front<br>hp1 start→8 a1 front |
| 7 **◀干预** | 2/2/0 | 0/0/2 | bg2 completed_stage a1 dep<br>bg2 attempt_end:ok a1<br>bg2 REQ_END:ok<br>hp2 queued a1 front<br>hp2 start→9 a1 front |
| 8 | 2/2/0 | 0/0/3 | hp1 completed_stage a1 front<br>hp1 queued a1 dep<br>hp3 queued a1 front<br>hp3 start→10 a1 front |
| 9 | 2/1/0 | 0/0/4 | hp2 completed_stage a1 front<br>hp2 queued a1 dep |
| 10 | 2/0/0 | 0/0/4 | hp3 completed_stage a1 front<br>hp3 queued a1 dep<br>bg3 attempt_end:attempt_timeout a1<br>bg3 REQ_END:attempt_timeout |
| 11 | 2/0/0 | 0/0/3 | bg4 attempt_end:attempt_timeout a1<br>bg4 REQ_END:attempt_timeout |
| 12 | 2/0/0 | 0/0/3 |  |
| 13 | 2/0/0 | 3/3/0 | hp1 start→15 a1 dep<br>hp2 start→15 a1 dep<br>hp3 start→15 a1 dep |
| 14 | 2/0/0 | 3/3/0 |  |
| 15 | 2/0/0 | 3/0/0 | hp1 completed_stage a1 dep<br>hp1 attempt_end:ok a1<br>hp1 REQ_END:ok<br>hp2 completed_stage a1 dep<br>hp2 attempt_end:ok a1<br>hp2 REQ_END:ok<br>hp3 completed_stage a1 dep<br>hp3 attempt_end:ok a1<br>hp3 REQ_END:ok |
| 16 | 2/0/0 | 3/0/0 |  |
| 17 | 2/0/0 | 3/0/0 |  |
| 18 | 2/0/0 | 3/0/0 |  |
| 19 | 2/0/0 | 3/0/0 |  |
| 20 | 2/0/0 | 3/0/0 |  |
| 21 | 2/0/0 | 3/0/0 |  |
| 22 | 2/0/0 | 3/0/0 |  |
| 23 | 2/0/0 | 3/0/0 |  |
| 24 | 2/0/0 | 3/0/0 |  |
| 25 | 2/0/0 | 3/0/0 |  |
| 26 | 2/0/0 | 3/0/0 |  |
| 27 | 2/0/0 | 3/0/0 |  |
| 28 | 2/0/0 | 3/0/0 |  |
| 29 | 2/0/0 | 3/0/0 |  |
| 30 | 2/0/0 | 3/0/0 |  |
| 31 | 2/0/0 | 3/0/0 |  |
| 32 | 2/0/0 | 3/0/0 |  |

终局计数 `{"hp": {"ok": 3}, "bg": {"ok": 2, "attempt_timeout": 2}}`，dep 超时后占槽合计 **0** 槽位毫秒。

## 反例乙 · 应收入口（干预拍 T=7）

### 基线：基线乙 · 宽入口 + 多重试

| t | front s/b/w | dep s/b/w | 事件 |
| - | - | - | - |
| 0 | 2/1/0 | 3/0/0 | bg1 queued a1 front<br>bg1 start→3 a1 front |
| 1 | 2/2/0 | 3/0/0 | bg2 queued a1 front<br>bg2 start→4 a1 front |
| 2 | 2/2/1 | 3/0/0 | bg3 queued a1 front |
| 3 | 2/2/1 | 3/1/0 | bg1 completed_stage a1 front<br>bg1 queued a1 dep<br>bg4 queued a1 front<br>bg3 start→6 a1 front<br>bg1 start→6 a1 dep |
| 4 | 2/2/0 | 3/2/0 | bg2 completed_stage a1 front<br>bg2 queued a1 dep<br>bg4 start→6 a1 front<br>bg2 start→7 a1 dep |
| 5 | 2/2/0 | 3/2/0 |  |
| 6 | 2/1/0 | 0/1/2 | bg1 completed_stage a1 dep<br>bg1 attempt_end:ok a1<br>bg1 REQ_END:ok<br>bg3 completed_stage a1 front<br>bg3 queued a1 dep<br>bg4 completed_stage a1 front<br>bg4 queued a1 dep<br>hp1 queued a1 front<br>hp1 start→9 a1 front |
| 7 **◀干预** | 2/2/0 | 0/0/2 | bg2 completed_stage a1 dep<br>bg2 attempt_end:ok a1<br>bg2 REQ_END:ok<br>hp2 queued a1 front<br>hp2 start→10 a1 front |
| 8 | 2/2/1 | 0/0/2 | hp3 queued a1 front |
| 9 | 2/2/3 | 0/0/3 | hp1 completed_stage a1 front<br>hp1 queued a1 dep<br>f1 queued a1 front<br>f2 queued a1 front<br>f2b queued a1 front<br>hp3 start→12 a1 front |
| 10 | 2/2/3 | 0/0/4 | hp2 completed_stage a1 front<br>hp2 queued a1 dep<br>f3 queued a1 front<br>f1 start→13 a1 front |
| 11 | 2/2/3 | 0/0/3 | bg3 attempt_end:attempt_timeout a1<br>bg3 retry_scheduled a1 |
| 12 | 2/2/3 | 0/0/3 | hp3 completed_stage a1 front<br>hp3 queued a1 dep<br>bg4 attempt_end:attempt_timeout a1<br>bg4 retry_scheduled a1<br>bg3 queued a2 front<br>f2 start→15 a1 front |
| 13 | 2/2/3 | 3/3/1 | f1 completed_stage a1 front<br>f1 queued a1 dep<br>bg4 queued a2 front<br>f2b start→16 a1 front<br>hp1 start→15 a1 dep<br>hp2 start→15 a1 dep<br>hp3 start→15 a1 dep |
| 14 | 2/2/3 | 3/3/1 |  |
| 15 | 2/2/2 | 3/2/0 | f2 completed_stage a1 front<br>f2 queued a1 dep<br>hp1 completed_stage a1 dep<br>hp1 attempt_end:ok a1<br>hp1 REQ_END:ok<br>hp2 completed_stage a1 dep<br>hp2 attempt_end:ok a1<br>hp2 REQ_END:ok<br>hp3 completed_stage a1 dep<br>hp3 attempt_end:ok a1<br>hp3 REQ_END:ok<br>f3 start→18 a1 front<br>f1 start→22 a1 dep<br>f2 start→22 a1 dep |
| 16 | 2/2/1 | 3/3/0 | f2b completed_stage a1 front<br>f2b queued a1 dep<br>bg3 start→19 a2 front<br>f2b start→23 a1 dep |
| 17 | 2/2/1 | 3/3/0 |  |
| 18 | 2/2/0 | 3/3/1 | f3 completed_stage a1 front<br>f3 queued a1 dep<br>f1 attempt_end:attempt_timeout a1<br>f1 retry_scheduled a1<br>f2 attempt_end:attempt_timeout a1<br>f2 retry_scheduled a1<br>f2b attempt_end:attempt_timeout a1<br>f2b retry_scheduled a1<br>bg4 start→20 a2 front |
| 19 | 2/2/2 | 3/3/1 | bg3 completed_stage a2 front<br>bg3 queued a2 dep<br>f3 attempt_end:attempt_timeout a1<br>f3 retry_scheduled a1<br>f1 queued a2 front<br>f2 queued a2 front<br>f2b queued a2 front<br>f1 start→22 a2 front |
| 20 | 2/2/3 | 3/3/2 | bg4 completed_stage a2 front<br>bg4 queued a2 dep<br>f3 queued a2 front<br>f4 queued a1 front<br>f2 start→23 a2 front |
| 21 | 2/2/3 | 3/3/1 | bg3 attempt_end:attempt_timeout a2<br>bg3 REQ_END:attempt_timeout |
| 22 | 2/2/2 | 3/2/0 | f1 completed_stage a1 dep<br>f1 completed_stage a2 front<br>f1 queued a2 dep<br>f2 completed_stage a1 dep<br>bg4 attempt_end:attempt_timeout a2<br>bg4 REQ_END:attempt_timeout<br>f2b start→25 a2 front<br>f1 start→29 a2 dep |
| 23 | 2/2/1 | 3/2/0 | f2 completed_stage a2 front<br>f2 queued a2 dep<br>f2b completed_stage a1 dep<br>f3 start→26 a2 front<br>f2 start→30 a2 dep |
| 24 | 2/2/1 | 3/2/0 |  |
| 25 | 2/2/0 | 3/3/0 | f2b completed_stage a2 front<br>f2b queued a2 dep<br>f4 start→27 a1 front<br>f2b start→32 a2 dep |
| 26 | 2/1/0 | 3/3/1 | f3 completed_stage a2 front<br>f3 queued a2 dep |
| 27 | 2/0/0 | 3/3/2 | f4 completed_stage a1 front<br>f4 queued a1 dep |
| 28 | 2/0/0 | 3/3/2 | f1 attempt_end:attempt_timeout a2<br>f1 REQ_END:attempt_timeout<br>f2 attempt_end:attempt_timeout a2<br>f2 REQ_END:attempt_timeout<br>f2b attempt_end:attempt_timeout a2<br>f2b REQ_END:attempt_timeout |
| 29 | 2/0/0 | 3/2/0 | f1 completed_stage a2 dep<br>f3 attempt_end:attempt_timeout a2<br>f3 REQ_END:attempt_timeout<br>f4 attempt_end:attempt_timeout a1<br>f4 retry_scheduled a1 |
| 30 | 2/1/0 | 3/1/0 | f2 completed_stage a2 dep<br>f4 queued a2 front<br>f4 start→32 a2 front |
| 31 | 2/1/0 | 3/1/0 |  |
| 32 | 2/0/0 | 3/0/0 | f2b completed_stage a2 dep<br>f4 completed_stage a2 front<br>f4 queued a2 dep<br>f4 attempt_end:deadline a2<br>f4 REQ_END:deadline |

终局计数 `{"hp": {"ok": 3, "deadline": 1}, "bg": {"ok": 2, "attempt_timeout": 6}}`，dep 超时后占槽合计 **20** 槽位毫秒。

### 缩入口：干预乙-缩入口 · front waiting 4→1

| t | front s/b/w | dep s/b/w | 事件 |
| - | - | - | - |
| 0 | 2/1/0 | 3/0/0 | bg1 queued a1 front<br>bg1 start→3 a1 front |
| 1 | 2/2/0 | 3/0/0 | bg2 queued a1 front<br>bg2 start→4 a1 front |
| 2 | 2/2/1 | 3/0/0 | bg3 queued a1 front |
| 3 | 2/2/1 | 3/1/0 | bg1 completed_stage a1 front<br>bg1 queued a1 dep<br>bg4 queued a1 front<br>bg3 start→6 a1 front<br>bg1 start→6 a1 dep |
| 4 | 2/2/0 | 3/2/0 | bg2 completed_stage a1 front<br>bg2 queued a1 dep<br>bg4 start→6 a1 front<br>bg2 start→7 a1 dep |
| 5 | 2/2/0 | 3/2/0 |  |
| 6 | 2/1/0 | 0/1/2 | bg1 completed_stage a1 dep<br>bg1 attempt_end:ok a1<br>bg1 REQ_END:ok<br>bg3 completed_stage a1 front<br>bg3 queued a1 dep<br>bg4 completed_stage a1 front<br>bg4 queued a1 dep<br>hp1 queued a1 front<br>hp1 start→9 a1 front |
| 7 **◀干预** | 2/2/0 | 0/0/2 | bg2 completed_stage a1 dep<br>bg2 attempt_end:ok a1<br>bg2 REQ_END:ok<br>hp2 queued a1 front<br>hp2 start→10 a1 front |
| 8 | 2/2/1 | 0/0/2 | hp3 queued a1 front |
| 9 | 2/2/1 | 0/0/3 | hp1 completed_stage a1 front<br>hp1 queued a1 dep<br>f1 queued a1 front<br>f2 queued a1 front<br>f2b queued a1 front<br>hp3 start→12 a1 front<br>f2 rejected a1 front<br>f2 attempt_end:queue_full a1<br>f2 retry_scheduled a1<br>f2b rejected a1 front<br>f2b attempt_end:queue_full a1<br>f2b retry_scheduled a1 |
| 10 | 2/2/1 | 0/0/4 | hp2 completed_stage a1 front<br>hp2 queued a1 dep<br>f2 queued a2 front<br>f2b queued a2 front<br>f3 queued a1 front<br>f1 start→13 a1 front<br>f2b rejected a2 front<br>f2b attempt_end:queue_full a2<br>f2b REQ_END:queue_full<br>f3 rejected a1 front<br>f3 attempt_end:queue_full a1<br>f3 retry_scheduled a1 |
| 11 | 2/2/1 | 0/0/3 | bg3 attempt_end:attempt_timeout a1<br>bg3 retry_scheduled a1<br>f3 queued a2 front<br>f3 rejected a2 front<br>f3 attempt_end:queue_full a2<br>f3 REQ_END:queue_full |
| 12 | 2/2/1 | 0/0/3 | hp3 completed_stage a1 front<br>hp3 queued a1 dep<br>bg4 attempt_end:attempt_timeout a1<br>bg4 retry_scheduled a1<br>bg3 queued a2 front<br>f2 start→15 a2 front |
| 13 | 2/2/1 | 3/3/1 | f1 completed_stage a1 front<br>f1 queued a1 dep<br>bg4 queued a2 front<br>bg3 start→16 a2 front<br>hp1 start→15 a1 dep<br>hp2 start→15 a1 dep<br>hp3 start→15 a1 dep |
| 14 | 2/2/1 | 3/3/1 |  |
| 15 | 2/2/0 | 3/2/0 | f2 completed_stage a2 front<br>f2 queued a2 dep<br>hp1 completed_stage a1 dep<br>hp1 attempt_end:ok a1<br>hp1 REQ_END:ok<br>hp2 completed_stage a1 dep<br>hp2 attempt_end:ok a1<br>hp2 REQ_END:ok<br>hp3 completed_stage a1 dep<br>hp3 attempt_end:ok a1<br>hp3 REQ_END:ok<br>bg4 start→17 a2 front<br>f1 start→22 a1 dep<br>f2 start→22 a2 dep |
| 16 | 2/1/0 | 3/3/0 | bg3 completed_stage a2 front<br>bg3 queued a2 dep<br>bg3 start→19 a2 dep |
| 17 | 2/0/0 | 3/3/1 | bg4 completed_stage a2 front<br>bg4 queued a2 dep |
| 18 | 2/0/0 | 3/3/1 | f1 attempt_end:attempt_timeout a1<br>f1 retry_scheduled a1 |
| 19 | 2/1/0 | 3/3/0 | bg3 completed_stage a2 dep<br>bg3 attempt_end:ok a2<br>bg3 REQ_END:ok<br>f2 attempt_end:attempt_timeout a2<br>f2 REQ_END:attempt_timeout<br>f1 queued a2 front<br>f1 start→22 a2 front<br>bg4 start→22 a2 dep |
| 20 | 2/2/0 | 3/3/0 | f4 queued a1 front<br>f4 start→22 a1 front |
| 21 | 2/2/0 | 3/3/0 |  |
| 22 | 2/0/0 | 3/2/0 | bg4 completed_stage a2 dep<br>bg4 attempt_end:ok a2<br>bg4 REQ_END:ok<br>f1 completed_stage a1 dep<br>f1 completed_stage a2 front<br>f1 queued a2 dep<br>f2 completed_stage a2 dep<br>f4 completed_stage a1 front<br>f4 queued a1 dep<br>f1 start→29 a2 dep<br>f4 start→24 a1 dep |
| 23 | 2/0/0 | 3/2/0 |  |
| 24 | 2/0/0 | 3/1/0 | f4 completed_stage a1 dep<br>f4 attempt_end:ok a1<br>f4 REQ_END:ok |
| 25 | 2/0/0 | 3/1/0 |  |
| 26 | 2/0/0 | 3/1/0 |  |
| 27 | 2/0/0 | 3/1/0 |  |
| 28 | 2/0/0 | 3/1/0 | f1 attempt_end:attempt_timeout a2<br>f1 REQ_END:attempt_timeout |
| 29 | 2/0/0 | 3/0/0 | f1 completed_stage a2 dep |
| 30 | 2/0/0 | 3/0/0 |  |
| 31 | 2/0/0 | 3/0/0 |  |
| 32 | 2/0/0 | 3/0/0 |  |

终局计数 `{"hp": {"ok": 4}, "bg": {"ok": 4, "attempt_timeout": 2, "queue_full": 2}}`，dep 超时后占槽合计 **8** 槽位毫秒。

### 停重试：干预乙-停重试 · 两类 limit 2→1

| t | front s/b/w | dep s/b/w | 事件 |
| - | - | - | - |
| 0 | 2/1/0 | 3/0/0 | bg1 queued a1 front<br>bg1 start→3 a1 front |
| 1 | 2/2/0 | 3/0/0 | bg2 queued a1 front<br>bg2 start→4 a1 front |
| 2 | 2/2/1 | 3/0/0 | bg3 queued a1 front |
| 3 | 2/2/1 | 3/1/0 | bg1 completed_stage a1 front<br>bg1 queued a1 dep<br>bg4 queued a1 front<br>bg3 start→6 a1 front<br>bg1 start→6 a1 dep |
| 4 | 2/2/0 | 3/2/0 | bg2 completed_stage a1 front<br>bg2 queued a1 dep<br>bg4 start→6 a1 front<br>bg2 start→7 a1 dep |
| 5 | 2/2/0 | 3/2/0 |  |
| 6 | 2/1/0 | 0/1/2 | bg1 completed_stage a1 dep<br>bg1 attempt_end:ok a1<br>bg1 REQ_END:ok<br>bg3 completed_stage a1 front<br>bg3 queued a1 dep<br>bg4 completed_stage a1 front<br>bg4 queued a1 dep<br>hp1 queued a1 front<br>hp1 start→9 a1 front |
| 7 **◀干预** | 2/2/0 | 0/0/2 | bg2 completed_stage a1 dep<br>bg2 attempt_end:ok a1<br>bg2 REQ_END:ok<br>hp2 queued a1 front<br>hp2 start→10 a1 front |
| 8 | 2/2/1 | 0/0/2 | hp3 queued a1 front |
| 9 | 2/2/3 | 0/0/3 | hp1 completed_stage a1 front<br>hp1 queued a1 dep<br>f1 queued a1 front<br>f2 queued a1 front<br>f2b queued a1 front<br>hp3 start→12 a1 front |
| 10 | 2/2/3 | 0/0/4 | hp2 completed_stage a1 front<br>hp2 queued a1 dep<br>f3 queued a1 front<br>f1 start→13 a1 front |
| 11 | 2/2/3 | 0/0/3 | bg3 attempt_end:attempt_timeout a1<br>bg3 REQ_END:attempt_timeout |
| 12 | 2/2/2 | 0/0/3 | hp3 completed_stage a1 front<br>hp3 queued a1 dep<br>bg4 attempt_end:attempt_timeout a1<br>bg4 REQ_END:attempt_timeout<br>f2 start→15 a1 front |
| 13 | 2/2/1 | 3/3/1 | f1 completed_stage a1 front<br>f1 queued a1 dep<br>f2b start→16 a1 front<br>hp1 start→15 a1 dep<br>hp2 start→15 a1 dep<br>hp3 start→15 a1 dep |
| 14 | 2/2/1 | 3/3/1 |  |
| 15 | 2/2/0 | 3/2/0 | f2 completed_stage a1 front<br>f2 queued a1 dep<br>hp1 completed_stage a1 dep<br>hp1 attempt_end:ok a1<br>hp1 REQ_END:ok<br>hp2 completed_stage a1 dep<br>hp2 attempt_end:ok a1<br>hp2 REQ_END:ok<br>hp3 completed_stage a1 dep<br>hp3 attempt_end:ok a1<br>hp3 REQ_END:ok<br>f3 start→18 a1 front<br>f1 start→22 a1 dep<br>f2 start→22 a1 dep |
| 16 | 2/1/0 | 3/3/0 | f2b completed_stage a1 front<br>f2b queued a1 dep<br>f2b start→23 a1 dep |
| 17 | 2/1/0 | 3/3/0 |  |
| 18 | 2/0/0 | 3/3/1 | f3 completed_stage a1 front<br>f3 queued a1 dep<br>f1 attempt_end:attempt_timeout a1<br>f1 REQ_END:attempt_timeout<br>f2 attempt_end:attempt_timeout a1<br>f2 REQ_END:attempt_timeout<br>f2b attempt_end:attempt_timeout a1<br>f2b REQ_END:attempt_timeout |
| 19 | 2/0/0 | 3/3/0 | f3 attempt_end:attempt_timeout a1<br>f3 REQ_END:attempt_timeout |
| 20 | 2/1/0 | 3/3/0 | f4 queued a1 front<br>f4 start→22 a1 front |
| 21 | 2/1/0 | 3/3/0 |  |
| 22 | 2/0/0 | 3/2/0 | f1 completed_stage a1 dep<br>f2 completed_stage a1 dep<br>f4 completed_stage a1 front<br>f4 queued a1 dep<br>f4 start→24 a1 dep |
| 23 | 2/0/0 | 3/1/0 | f2b completed_stage a1 dep |
| 24 | 2/0/0 | 3/0/0 | f4 completed_stage a1 dep<br>f4 attempt_end:ok a1<br>f4 REQ_END:ok |
| 25 | 2/0/0 | 3/0/0 |  |
| 26 | 2/0/0 | 3/0/0 |  |
| 27 | 2/0/0 | 3/0/0 |  |
| 28 | 2/0/0 | 3/0/0 |  |
| 29 | 2/0/0 | 3/0/0 |  |
| 30 | 2/0/0 | 3/0/0 |  |
| 31 | 2/0/0 | 3/0/0 |  |
| 32 | 2/0/0 | 3/0/0 |  |

终局计数 `{"hp": {"ok": 4}, "bg": {"ok": 2, "attempt_timeout": 6}}`，dep 超时后占槽合计 **13** 槽位毫秒。

