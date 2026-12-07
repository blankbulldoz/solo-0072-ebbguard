# 退潮 · 服务过载演练

退潮让 SRE 用同一份原始请求复演两版止损策略。浏览器里可以看到逻辑请求是否按期完成、一次重试何时产生，以及调用方超时后后台工作还占了多少槽位。内置的港口查询链会在中途把依赖池降至零槽，适合先走一遍对照和放行复核。

## 启动

需要 Python 3.10 或更新版本和现代浏览器，使用标准库，无需安装 Python 包。进入项目目录运行：

```bash
python3 -m ebbguard
```

打开 `http://127.0.0.1:8786`，选择「复演内置样例」。对照下方可切换请求或资源池，展开输入可查看原始到达和半开容量区间。选择「填入示例输入」可在编辑框修改录制、策略及门槛。交接包可下载后交给另一个实例独立复算或接续。

另起一个隔离实例：

```bash
python3 -m ebbguard --port 8787 --data .ebbguard/receiver.sqlite3
```

默认目录文件是 `.ebbguard/ebb-workbench.sqlite3`。目录仅移到其他实例即可重新打开，但需要在服务停止时管理该文件。正常交接使用可复算的 JSON 包。项目使用单机离线演练，启动不访问外部服务。

## 输入约定

`examples/frontdoor.json` 包含 `scenario`、`before`、`after` 和 `limits` 四个 JSON 值。可直接把对应值贴入各编辑框。录制提供观测长度 `span`、资源池 `pools`、请求类 `classes` 和 `requests`。请求的 `work` 按类的 `route` 顺序给出各阶段耗时。容量窗 `[start,end)` 内可低至零。原始流量上限为 400 个请求、8 个池、12 个类和每条路由 4 个阶段。编号应为 1 至 40 位字母、数字、短横线或下划线，首位为字母或数字。

策略用 `queues` 恰好覆盖全部池，用 `retries` 恰好覆盖全部类。`limit` 包含首次尝试，`timeout` 从本次尝试开始计算，`backoff` 是单次终结到下一次尝试的时间。队列 `waiting` 指同拍完成分派后可继续等待的数量。门槛 `min_bps` 为及时率基点，`max_after_timeout_ms` 为全体资源池的超时后槽位毫秒上界。每个请求只有一个逻辑终局，分母包含所有原始请求。没有样本的类提供「证据不足」结果。

## 带副作用的写链路

请求类可用 `commit_stage` 标明哪一段会提交副作用：取 `0` 表示只读类，取路由末段序号（如两段路由取 `2`）表示写入类。写入类的同键请求在该阶段前先经过按请求类隔离的同键操作登记处：

- 任一时刻每个 `(请求类, 键)` 至多有一个写入；后到的重复请求按 `duplicate` 约定处置，`wait` 为等待并共享同一结果，`backoff` 为立即取得可重试的 `write_busy`。
- 只有副作用阶段实际完成才算提交，提交可晚于发起它的尝试超时；超时后的后台写入继续占槽直到提交。
- 提交结果保留 `retain_ms` 毫秒，期内同键命中旧结果不再占用写池；到期同拍先交割过期，再允许同键发起新操作。
- 等待共享的请求仍受各自的调用方期限约束；同拍提交先于期限处理，先到期者按期限终局，不会被延后的提交改写。
- 原始请求允许在同一请求类内复用同一编号，复演按同拍 `(到达, 类, 键)` 次序赋予从 1 起的到达序号 `occ`，事件、台账和追查都带序号，跨类同键互不影响。

轮次结果的 `writes` 给出写操作台账 `ledger`（发起到达、开写、提交、保留到期、等待与复用分别落在哪个请求）与汇总 `summary`（副作用次数、共享等待数、保留期复用数、写池清单）。副作用次数与写池物理占槽逐条相等，可与调用方结果、池采样的 `busy` 各自核对。

双池写保护样例在 `examples/writechain.json`，覆盖首次尝试在写池先超时、重试与同键新请求在提交前到达、提交与到达同拍、保留期边缘以及退避忙碌和跨类同键隔离。本机核对：

```bash
python3 -m examples.write_walk
```

## 同源接口

前缀为 `/api/ebb/`，请求体使用 `application/json`。`id` 均为 64 位摘要，`key` 是对应请求或资源池的编号。

| 方法 | 路径 | 输入与结果 |
| --- | --- | --- |
| GET | `sample`、`catalog` | 内置样例，或已有录制、轮次及交接包 |
| POST | `scenarios` | 接受 `scenario` 的值，返回内容编号及规范化录制 |
| GET | `scenarios/{id}`、`scenarios/{id}/demand`、`scenarios/{id}/capacity` | 录制、原始到达、容量片段 |
| POST | `runs` | `{scenario_id, policy}`，返回轮次摘要 |
| GET | `runs/{id}`、`runs/{id}/requests/{key}`、`runs/{id}/pools/{key}` | 轮次摘要、请求证据、池证据 |
| GET | `runs/{id}/classes/{class}/requests/{key}`（可再附 `/occ/{n}`） | 按请求类追查同键请求组或某次到达 |
| POST | `compare` | `{before, after}`，要求同录制及同复演规约 |
| POST | `gates` | `{run_id, limits}`，返回逐类门槛及超时后占槽结论 |
| POST | `packets` | `{run_id}`，按内容封存完整演练包 |
| GET | `packets/{id}` | 交接包 JSON |
| POST | `verify`、`restore` | 交接包 JSON，独立复算或原子接续 |

## 本机验证

```bash
python3 -m compileall -q ebbguard examples
python3 -m examples.walk
python3 -m examples.write_walk
```

有界生产流程检查会启动隔离的本机实例，使用真实 HTTP 入口并输出 11 项工作流结果。它还检查同拍交割、容量降至零、空样本、异源对照、篡改交接包和重启后接续。写链路检查独立核对副作用次数、调用方写角色、保留期边缘与写池占用。后续自动化测试套件保持延后。
