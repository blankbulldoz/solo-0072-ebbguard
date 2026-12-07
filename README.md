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
python3 -m compileall -q ebbguard examples checks
python3 -m examples.walk
python3 -m checks.run
```

有界生产流程检查会启动隔离的本机实例，使用真实 HTTP 入口并输出 11 项工作流结果。它还检查同拍交割、容量降至零、空样本、异源对照、篡改交接包和重启后接续。

`python3 -m checks.run` 是发布前可重复运行的同拍次序检查。它不把任何一次复演结果录成预期，而用三组独立证据核对同一毫秒里完成、超时、降容和重试抢顺序的情况：

1. **手算反例**（`checks/hand_cases.py`）：9 份只含公开输入的小录制，预期是逐拍手推的常量。独立模型与产品复演都必须与常量一致。其中两份专门构造“逻辑终局相同、占槽不同”，证明成功数相同仍可被区分。
2. **跨边界扫描**（`checks/sweep.py`）：固定种子生成 400 份小录制，让完成与两类期限同拍、队列到期与分派同拍、降容窗起止与恢复、退避落点、队尾拒绝和链式阶段彼此相邻。独立模型与产品复演逐条比较逻辑终局、事件先后、逐拍池采样、占槽片段和随后请求去向。
3. **故障注入自证**（`checks/spec_model.py`）：把六类已知错误规则注入独立模型，要求手算与扫描都确实报错。这些故障包括完成抢在期限之前、后台提前释放槽、到期尝试再占槽、降零同拍仍分派新阶段、退避落在期限仍重试。

独立模型 `checks/spec_model.py` 只按 `PROJECT_SPEC.md` 的文字重写事件次序、生命周期和占槽记账，不导入 `ebbguard` 的复演实现。报告末段说明哪种错误仍可能漏掉：手算只覆盖已想到的竞争位置；扫描受生成器形状限制；若产品与独立模型都把同一句规范读错，两边一致也无法暴露。后续自动化测试套件保持延后。
