# 退潮 · 服务过载演练

退潮让 SRE 用同一份原始请求复演两版止损策略。浏览器里可以看到逻辑请求是否按期完成、一次重试何时产生，以及调用方超时后后台工作还占了多少槽位。内置的港口查询链会在中途把依赖池降至零槽，适合先走一遍对照和放行复核。

## 启动

需要 Python 3.10 或更新版本和现代浏览器，使用标准库，无需安装 Python 包。进入项目目录运行：

```bash
python3 -m ebbguard
```

打开 `http://127.0.0.1:8786`，选择「复演内置样例」。对照下方可切换请求或资源池，展开输入可查看原始到达和半开容量区间。选择「填入示例输入」可在编辑框修改录制、策略及门槛。交接包可下载后交给另一个实例独立复算或接续。

发布前挑入口放量档位时，使用「档位试算」区：勾选一份或多份同链路录制，填固定长度毫秒窗、整数档位区间和复演预算，或直接点「载入 · 入口尖峰组 / 下游降容组」一键收录并试算两组验证录制。

另起一个隔离实例：

```bash
python3 -m ebbguard --port 8787 --data .ebbguard/receiver.sqlite3
```

默认目录文件是 `.ebbguard/ebb-workbench.sqlite3`。目录仅移到其他实例即可重新打开，但需要在服务停止时管理该文件。正常交接使用可复算的 JSON 包。项目使用单机离线演练，启动不访问外部服务。

## 输入约定

`examples/frontdoor.json` 包含 `scenario`、`before`、`after` 和 `limits` 四个 JSON 值。可直接把对应值贴入各编辑框。录制提供观测长度 `span`、资源池 `pools`、请求类 `classes` 和 `requests`。请求的 `work` 按类的 `route` 顺序给出各阶段耗时。容量窗 `[start,end)` 内可低至零。原始流量上限为 400 个请求、8 个池、12 个类和每条路由 4 个阶段。编号应为 1 至 40 位字母、数字、短横线或下划线，首位为字母或数字。

策略用 `queues` 恰好覆盖全部池，用 `retries` 恰好覆盖全部类。`limit` 包含首次尝试，`timeout` 从本次尝试开始计算，`backoff` 是单次终结到下一次尝试的时间。队列 `waiting` 指同拍完成分派后可继续等待的数量。门槛 `min_bps` 为及时率基点，`max_after_timeout_ms` 为全体资源池的超时后槽位毫秒上界。每个请求只有一个逻辑终局，分母包含所有原始请求。没有样本的类提供「证据不足」结果。

## 入口档位试算

`POST /api/ebb/sweeps` 在同一批原始录制上扫描入口放量档位 N。请求体为 `{scenario_ids, window_ms, tier_min, tier_max, policy, limits, max_replays}`：

- 时间轴从 0 起按 `window_ms` 切成固定长度半开窗 `[k·W,(k+1)·W)`；每个窗内按既有同拍次序（到达时刻、请求标识）取前 N 个原始请求放行。
- 被挡请求在到达同拍终结为 `entry_blocked`：不安排期限、不创建尝试、不占槽，但仍计入其请求类的及时率分母（非及时）。已入场请求完全沿用 `policy` 的排队、超时、退避与重试。
- 每个「录制 × 档位」执行一次完整复演，再用 `limits` 做逐类及时率与超时后槽位毫秒判定；只有某档在**每一份**所选录制上都为 `pass` 才是有证据安全档。任一录制出现硬性 `fail` 即证伪该档并附反例；零样本类为 `unknown`，该档记缺证、不得推荐。
- 合格档位不假设连续：挡得少可能带来更多下游重试，重试又可能在容量恢复后及时成功收敛，因此报告保留全部档位状态，推荐只取最高的 `safe` 档。
- `max_replays` 限制完整复演次数（同一档位和录制算一次）。调度次序固定为档位自低到高、同档按录制选择顺序；预算截断后返回最高有证据安全档、每个已证伪档位的反例、连续的未确认区间，以及 `higher_tier_possible`（区间内推荐档之上是否仍有未证伪档位）与 `search_complete`。
- 一次试算内的全部录制必须共享相同的资源池与请求类编号，`policy` 与 `limits` 须恰好覆盖它们；结构或覆盖不符返回 400，未知录制返回 404。

`GET /api/ebb/trial-samples` 发布 `examples/trials/` 下的两组可复算验证包：`entry-spike`（入口尖峰，主录制的合格档为不连续的 `[5,7]`，N=6 被占槽拒绝，N=1–4 被及时率拒绝，N=8–16 被超时后占槽拒绝）与 `downstream-degrade`（下游降容，主录制安全带 `[6,9]`，N=1–5 被及时率拒绝，N=10–18 被后台占槽拒绝）。

## 同源接口

前缀为 `/api/ebb/`，请求体使用 `application/json`。`id` 均为 64 位摘要，`key` 是对应请求或资源池的编号。

| 方法 | 路径 | 输入与结果 |
| --- | --- | --- |
| GET | `sample`、`catalog` | 内置样例，或已有录制、轮次及交接包 |
| GET | `trial-samples` | 两组内置档位试算录制包（入口尖峰、下游降容） |
| POST | `scenarios` | 接受 `scenario` 的值，返回内容编号及规范化录制 |
| GET | `scenarios/{id}`、`scenarios/{id}/demand`、`scenarios/{id}/capacity` | 录制、原始到达、容量片段 |
| POST | `runs` | `{scenario_id, policy}`，返回轮次摘要 |
| GET | `runs/{id}`、`runs/{id}/requests/{key}`、`runs/{id}/pools/{key}` | 轮次摘要、请求证据、池证据 |
| POST | `compare` | `{before, after}`，要求同录制及同复演规约 |
| POST | `gates` | `{run_id, limits}`，返回逐类门槛及超时后占槽结论 |
| POST | `sweeps` | `{scenario_ids, window_ms, tier_min, tier_max, policy, limits, max_replays}`，预算化档位扫描与推荐报告 |
| POST | `packets` | `{run_id}`，按内容封存完整演练包 |
| GET | `packets/{id}` | 交接包 JSON |
| POST | `verify`、`restore` | 交接包 JSON，独立复算或原子接续 |

## 本机验证

```bash
python3 -m compileall -q ebbguard examples
python3 -m examples.walk
python3 -m examples.sweep_walk
```

有界生产流程检查会启动隔离的本机实例，使用真实 HTTP 入口并输出 11 项工作流结果。它还检查同拍交割、容量降至零、空样本、异源对照、篡改交接包和重启后接续。`examples.sweep_walk` 同样启动隔离实例，用两组试算录制核对档位口径、非连续合格档、双重拒绝、预算计数、反例与未确认区间、缺证和输入边界（89 项断言）。后续自动化测试套件保持延后。
