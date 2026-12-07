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

### 单池保留配额与借槽（可选）

默认每个池仍是全局 FIFO。需要让交互类在下游有保留槽、避免离线回填把它卡到超时时，可在**单个**池的队列行上加可选 `protection`（不加则该池与旧轮次完全同口径）：

```json
{"key": "index", "waiting": 4, "protection": {
  "class": "lookup", "reserve": 2,
  "max_borrow_ms": 4, "max_extra_wait_ms": 2}}
```

- `class` 是受保护的请求类编号，其路由必须经过该池；`reserve` 是保留配额，规范化时不得超过池的常态槽位，调度时再按**当前容量**封顶（降容窗内 `有效配额 = min(reserve, slots_at(此刻))`，容量降到零即无保留槽）。
- 调度分波：保护队列有等待者时，同拍交割/降容腾出的容量先分派保护类，直到 `reserve` 个保留槽由保护占用（`started` 事件车道为 `reserve-p`）或保护队列清空；配额已满后保护类仍可使用普通容量（车道 `common`）。
- 保护队列为空时，普通队列先按原入队先后使用非保留的普通容量；普通容量用尽后，队首普通任务才可**借用空着的保留槽**（车道 `reserve-borrow`）。借用非抢占：已借出的槽位跑到该阶段结束，降容不中断在途工作；保护到达后新释放的容量仍先补保护。
- 普通队列内部始终按入队先后；借用闸口不满足时队首不跳过，保留槽本拍空置并产生 `borrow_denied` 事件。
- 两个值班约束均可独立省略：`max_borrow_ms` 限制单次借用时长（该阶段耗时超过它即拒绝，原因 `borrow_duration`）；`max_extra_wait_ms` 要求「下一拍若来保护请求，因本次借用额外等待的时间」不超过该值——风险按 `max(0, 本借用释放时刻 - 时钟下一拍时刻)` 计算（若下一拍就是借用自身的完成拍，同拍先交割后到达，风险为 0），超限拒绝原因 `protected_wait_risk`，事件附带 `next_tick/risk_ms/limit_ms`。
- 降容本身造成的等待与借槽造成的等待分开：池追查样本新增 `protected_waiting/normal_waiting/reserved/borrowed` 列，池摘要 `reservation` 给出授予/拒绝计数与有效配额下限；请求轨迹里的 `borrow_denied`、`started.lane/borrow` 可逐拍核对归因。

`examples/reservation.json` 是可直接贴入浏览器的同拍三重事件样例（借槽完成、保护到达、降容落在同一拍）。完整断言与 HTTP/交接包核对见 `python3 -m examples.reservation_walk`，标准库 unittest 入口为 `python3 -m unittest discover -s tests`。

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
| POST | `packets` | `{run_id}`，按内容封存完整演练包 |
| GET | `packets/{id}` | 交接包 JSON |
| POST | `verify`、`restore` | 交接包 JSON，独立复算或原子接续 |

## 本机验证

```bash
python3 -m compileall -q ebbguard examples
python3 -m examples.walk
python3 -m examples.reservation_walk
python3 -m unittest discover -s tests
```

`examples.walk` 经真实 HTTP 入口输出 11 项工作流结果。它还检查同拍交割、容量降至零、空样本、异源对照、篡改交接包和重启后接续。`examples.reservation_walk` 额外核对：同一拍恰好发生借槽完成、保护请求到达与降容时的事件次序和保护优先补槽；短任务获批借用；超长任务与跨降容/高释放风险任务分别被两道借用闸拒绝；配额按当前容量封顶；未配置 `protection` 的旧策略与旧边界样例逐值不变，含保护配置的交接包可独立复算。后续自动化测试套件保持延后。
