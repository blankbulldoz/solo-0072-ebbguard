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

## 录制缩减（交给依赖方的小复现）

止损回退在全量录制里可见时，可用 `POST /api/ebb/reductions` 把它压成最小配对见证。作业选择同一份录制上的两套策略（内联 `scenario`+`before`+`after`，或 `scenario_id`+`before_run_id`+`after_run_id`），并给出：

- `keep`：唯一必须保留的原始请求编号；`pool`：事故资源池编号；
- `window`：事故半开窗 `{"start": ms, "end": ms}`（左闭右开，终点不超过 `span`）；
- `min_delta`：窗内该池「候选超时后占槽槽位毫秒 − 旧策略」至少要多出的整数；
- `budget`：配对复演预算，即最多实际执行多少个删除集合（每个集合各跑旧/候选一次，缓存不重复计数；缺省 256，上限 100000）。

证据谓词是三条合取：缩减后 `keep` 在旧策略下 `ok` 且终结不晚于期限；在候选下非 `ok`；窗内指定池的超时后占槽尾段（尝试逻辑终结到物理释放的片段）与事故窗的交长之和，候选减旧不小于 `min_delta`。缩减**只删除可选原始请求**：池、降容窗、`span`、类以及幸存请求的到达、耗时与编号逐字段不变，所以见证录制可经 `POST /scenarios` 重新收录（内容摘要相同），并经 `POST /runs` 在两边重跑出同一轮次，再用 `compare`、`packets`、`verify`、`restore` 交给依赖方独立复算。

删除谓词对删法**不单调**：删一个请求可能取消一串重试，也可能放走下游长任务；单删 A、单删 B 都丢证据而联删 A+B 成立是被显式支持的情形。搜索按「根校验 → 单删扫描 → 贪心递减 → 配对/成块联删 → 再贪心 → 单删/真子集/全空间证明」的确定次序在预算内推进。报告（`kind` 为 `ebb-recording-reduction-v1`）给出：

- `witness`：目前删除最多（请求最少）的见证，含可直接收录的 `scenario`、三条证据的逐条数值、落盘后的 `scenario_id`/`before_run_id`/`after_run_id`；
- `search.evaluations`：每个已查删除集合的成立性、窗内差值与 K 的两侧终局；`search.budget` 计数；
- `deletion_range`：合法可删集合、当前见证仍可继续试的单删/联删/成块前沿与各证明层级还差多少预算；
- `minimality.level`：`global`（全部 2^n 个删法已穷尽，全局基数最小）、`inclusion`（见证的全部进一步删除子集均失败）、`single`（仅证明再删任意一个保留请求都失败，即 1-极小；非单调下不蕴含包含极小）或 `best_effort`（预算截断，不提供证明），并附中文结论。

内置校验例 `examples/reductions/joint-contention.json`（经 `GET /api/ebb/reduction-samples` 发布，浏览器「录制缩减」面板可一键载入）构造了「必须保留前置争抢 C；单删 A（差值 10）、单删 B（差值 11）均低于下限 12；联删 A+B 差值 16 成立，最小见证只剩 {C,K}」的真实引擎景观；`python3 -m examples.reduce_walk` 用真实 HTTP 入口校验该例、预算档位、重新收录、两边重跑、异实例交接恢复与全部边界。

## 同源接口

前缀为 `/api/ebb/`，请求体使用 `application/json`。`id` 均为 64 位摘要，`key` 是对应请求或资源池的编号。

| 方法 | 路径 | 输入与结果 |
| --- | --- | --- |
| GET | `sample`、`catalog` | 内置样例，或已有录制、轮次及交接包 |
| POST | `scenarios` | 接受 `scenario` 的值，返回内容编号及规范化录制 |
| GET | `scenarios/{id}`、`scenarios/{id}/demand`、`scenarios/{id}/capacity` | 录制、原始到达、容量片段 |
| POST | `runs` | `{scenario_id, policy}`，返回轮次摘要 |
| GET | `runs/{id}`、`runs/{id}/requests/{key}`、`runs/{id}/pools/{key}` | 轮次摘要、请求证据、池证据 |
| POST | `compare` | `{before, after}`，要求同录制及同复演规约 |
| POST | `gates` | `{run_id, limits}`，返回逐类门槛及超时后占槽结论 |
| POST | `reductions`（别名 `reduce`） | 录制缩减作业，返回当前最小见证、预算用量、删除前沿与最小性层级 |
| GET | `reductions/{id}` | 已存档的缩减结论 JSON |
| GET | `reduction-samples` | 内置录制缩减校验样例包（联合删除陷阱例） |
| POST | `packets` | `{run_id}`，按内容封存完整演练包 |
| GET | `packets/{id}` | 交接包 JSON |
| POST | `verify`、`restore` | 交接包 JSON，独立复算或原子接续 |

## 本机验证

```bash
python3 -m compileall -q ebbguard examples
python3 -m examples.walk
python3 -m examples.reduce_walk
python3 -m unittest discover -s tests
```

有界生产流程检查会启动隔离的本机实例，使用真实 HTTP 入口并输出 11 项工作流结果。它还检查同拍交割、容量降至零、空样本、异源对照、篡改交接包和重启后接续。录制缩减检查（`python3 -m examples.reduce_walk`，88 项断言）额外校验联合删除陷阱例的完整删除景观、预算 2/7/8 档位、global 最小性证明、缩减录制重新收录与两边重跑、见证包异实例恢复及输入边界；`tests/test_reduction.py` 覆盖窗内占槽口径、非单调搜索调度、参数校验与 Workbench 持久化。后续自动化测试套件保持延后。
