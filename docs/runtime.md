# 运行与接入

## 先明确谁负责什么

项目负责人提出目标、确定要解决的问题、决定是否改变方向。主控依据状态提出下一项工作，在授权范围内领单。外层程序负责把工作约定编译成计划、接收报告、读回原件、核验并调用执行器。一次性的结构化计划和数据核验器由工程侧准备。无需让项目负责人逐条填写表格、拷贝回执。

这里的“独立”有明确的前提。主控和执行者只应拥有 MCP 工具及各自授权的工作区。生产环境应把管理命令、证据读取和执行入口交给单独的受信进程。此候选版没有实施操作系统级的账号、目录或作业权限隔离。同一用户有权限运行 CLI 或改数据库时，仍能绕过应用层约束。

## 启动一个本地测试项目

在仓库根目录运行。可把 `python3` 替换成 Windows 的 `py -3`。假设与源码仓库同级的 `private/` 为独立试用目录。重复初始化同一个项目会被拒绝。

```sh
python3 -B -m zstack init --db ../private/sandbox.sqlite --project catalog --controller desk --plan examples/research.json
python3 -B -m zstack resume --db ../private/sandbox.sqlite --project catalog
python3 -B -m zstack status --db ../private/sandbox.sqlite --project catalog
python3 -B -m zstack history --db ../private/sandbox.sqlite --project catalog --after 0
```

`resume` 优先展示问题、反证和受影响动作。详细视图保留工单、来源、执行者和未完成条件。历史按 seq 每次最多取 100 条，把最后一个 seq 传给下一次的 `--after` 即可。每条历史包含项目版本、任期和时间。一个数据库可独立保存多个项目。数据库和事件含本地工作记录，请置于受控目录。

源码可直接运行。若需要独立副本，先指定一个不存在或专用的用户根目录试装。以下指令不改日常配置。

```sh
python3 -B install.py --runtime --home ../private/trial-home --dry-run
python3 -B install.py --runtime --home ../private/trial-home
```

在 `../private/trial-home/.zstack/runtime` 内可运行相同的模块入口。源码示例保留在原仓库。安装器仅更新受管理且未经手动修改的文件。独立运行时安装不覆盖项目嵌入的版本或登录凭据。默认的 `install.py` 只安装双端技能及规则。已有标准双端入口的设备可用[同步命令](../README.md#一次同步已有安装)更新独立运行时和入口。不要把试装目录当作生产配置根。

## 计划与修改

一个项目有一个当前问题和一组可证伪假设。参考 `examples/research.json`。每项工作引用一个假设 ID，包含具体目的和前置证据。前置关系必须无环。

| 类型 | 规则 |
| --- | --- |
| probe | 可派发的一项核验，限定 workers、checks 和遇到反证后要辨别的 if_held 问题 |
| action | 预先登记的动作，必须依赖至少一个 probe。所有前提都经核验才可签发 |
| 提案（通过 `propose` 提交） | 可记录建议及预期价值，不加入计划的任务节点 |

判据为字段到 `[运算符, 阈值]` 的映射。数值支持 gt、ge、lt、le、eq。字符串和布尔值支持 eq。缺字段、类型错误和无报告都表示缺交付。值为 false 不等于数值 0。数值未达预设条件即暂停相关依赖，独立任务照常可做。反证产生的问题由计划作者预设，无法自动发现新的问题。

## 主控入口和权限

MCP 采用按行分隔的 JSON-RPC stdio。下列命令供宿主按进程启动，不监听网络端口。实际客户端接入时使用绝对数据库路径，工作目录指向仓库根或独立运行时。只在已授权的隔离配置中注册。

```sh
python3 -B -m zstack mcp --db ../private/sandbox.sqlite --project catalog --controller desk --epoch 1
```

| 工具 | 参数 | 含义 |
| --- | --- | --- |
| zstack_status | 无 | 读取全局状态与待核验事项 |
| zstack_brief | task | 查看任务、假设、前置来源和成功判据 |
| zstack_propose | parent、title、expected，可选 reason | 将延伸方向列入待议，保留最近 16 条供接续，完整记录可查历史 |
| zstack_dispatch | task、worker | 领取已授权工单。只有 created 为 true 时才发起新的委派 |

主控按现有委派规范保留 worker 入口，随后逐行传递 `brief.instruction`。不要改工单号。重发相同的领单请求返回既有工单。现有主控若在领单与实际发送之间退出，系统不会猜测它是否已发送。应先核查原线程，再由受信主控办理交接。只有经过已绑定通道的操作才受本版本的控制。

`running` 表示工单未结，不能证明执行者已开工。`tasks[].receipt` 和接续分支显示最近的回执层次。领单占位为 `claimed`，绑定线程为 `bound`，已有进度为 `progress`，受阻为 `blocked`，已报结果但尚待核实终态为 `reported`。换人时一起核对 `worker` 与 `attempt`。以上状态均不能替代正式核验。

## 接收反馈

执行者在自己的公开答复中独立写一行，工单号使用实际值。summary 是观察内容，facts 携带测量。输入中不允许夹带可执行命令。

```text
ZSTACK/1 {"attempt":"工单号","kind":"counter","summary":"四批查询的首条结果均未变化","facts":{"changed":0,"batches":4}}
```

progress 表示进度，counter 会立刻暂停依赖项，blocked 表示受阻，result 等待完整的终态和独立核验。只读取已写完的助手消息，忽略用户、工具以及其他工单。原始命令或普通自然语言回复不能自动充当正式交付。无有效交付的已结束工单标为 missing，可改派至计划中的其他执行者。此版本不会自动购买额度或启动另一个模型。

本机可使用 T3 v2 的只读投影。父线程 ID 必须是本次已授权的那一条。只搜索直接子线程首条用户消息中的工单行。没有唯一匹配就不绑定。前台 `watch` 进程按指定间隔检查，用 Ctrl+C 结束。只读一次用 `sync` 替换 `watch` 并去掉间隔参数。

```sh
python3 -B -m zstack watch --db ../private/sandbox.sqlite --project catalog --t3-db /path/to/statev2.sqlite --parent PARENT_THREAD_ID --interval 5
```

同一答复可分行包含反证和最终结果，反证不会被覆盖。无消息的活跃线程保持等待，结束仍无交付时标为 missing。本机表结构不兼容、缺少 WAL 旁文件或报告损坏时返回错误，不能据此确认成功。远端没有本地投影时，可信适配器要用 T3 原生读回取得相应环境的完整公开快照。每份快照需含 thread.threadId、thread.status、hasMore 和 items 数组。每条消息需有稳定 position、type、status、text。多轮适配器须逐条提供所属轮次的 runStatus。旧单轮快照兼容省略，混合轮次省略将无法区分早先失败的交付。提交时用完整快照。若有分页、内容截断或仍在流式输出则不确认交付。不同来源的 position 不得混用。

## 受信接口

管理程序可直接调用 `zstack.runtime.apply(db, operation, data)`。也可通过下列命令从 JSON 文件传入请求内容。project 由 CLI 提供。除 ingest 外，所有变更均需带当前 controller 和整数 epoch。初次任期为 1，换人或换计划后加 1。

```sh
python3 -B -m zstack call handoff --db ../private/sandbox.sqlite --project catalog --input ../private/handoff.json
```

`../private/handoff.json` 示例

```json
{"controller":"desk","epoch":1,"to":"next","reason":"切换主控并保留当前问题与反证"}
```

| 操作 | 其余参数 | 行为 |
| --- | --- | --- |
| focus | topic，传 null 结束 | 专注讨论，不更换目标或改变授权 |
| handoff | to、reason | 旧主控不能更改状态，已完成证据和暂停保留，仍在途的旧工单失效 |
| revise | plan、reason | 归档旧状态并启动新版本，重新取证。旧工单不能复用 |
| bind | task、attempt、thread | 将指定工单绑定到一个明确的线程 |
| ingest | task、attempt、snapshot | 导入一份公开快照。旧工单不改变当前状态 |
| verify | task、attempt、source、facts | 核对来自原始数据的独立测量，排除 T3 报告作为第二来源 |
| record | expected_version、entry | 将核对后的项目判断和未决项追加到账本，详见[写入边界](project.md#正式判断与证据更新) |
| update | expected_version、source、task、evidence，可附 focus、plan 和 reason | 原子更新当前快照，保留历史 |
| release | task | 原子签发一次本地订单，无外部副作用。正式动作仍需经过执行器 |

管理接口也接受主控的四个操作，名称去掉 zstack_ 前缀。原件的真实性需要受信核验器保障。运行时比较格式、数值和判据，不会凭借路径字符串证明来源可信。发生明确反证、来源冲突或前提失效后，不自动恢复同一工作。确需更改前提时，受信管理器记录原因后换版。

## 运行受控动作

`zstack.executor.execute(db, request, refresh=..., remeasure=..., handlers=...)` 只接受由宿主代码登记的回调。request 指定 project、controller、epoch 和 task。refresh 接收任务卡，须返回该线程刚读取的完整快照。remeasure 逐项重读直接与传递依赖的原始数据，返回仅含 source 和 facts 的字典。新启动缺此回调时拒绝执行。handlers 根据项目、版本、动作三元组查找零参数函数。函数返回非空 JSON 对象作为回执。完整示例见 `examples/rehearse.py` 和 `tests/test_actions.py`。

交班后，未预约的旧订单可以在重新核验后按原编号接管。已预约、执行不明或已完成的订单禁止重新启动。新的独立反证可将已接受的任务重新转为 held。旧任期补交的反证单列待核，不修改当前任期的授权。失败轮次的正面结果、残页消失的结果均不能用作有效交付。

签发后仍要重读证据并在 SQLite 事务内核验状态，取得执行权才调用外部函数。并发或重试只能取得一次执行权。回调崩溃或回执丢失时留在 reserved 或 uncertain，先查本地作业原件，不能盲目重试。该设计不能提供任意远程服务的恰好一次语义。任务启动后才出现的反证无法撤销已产生的副作用。

## 工程验收

```sh
python3 -B -m unittest discover -s tests -v
```

重点检查冷启动后是否回到原问题、拒接是否被识别、缺失证据是否被挡住、旧结果和重复命令是否生效，以及独立工作能否继续。测试运行时只用临时目录。不同提供方的真实接续效果按[验收指南](acceptance.md)单独评估。

## 受管工作与局部修订

宿主通过受信管理入口操作，沿用 project、controller、epoch 和原始用户依据。以下变更均不加入模型侧 MCP。受信宿主负责核对原始授权，字符串引用本身无法证明用户身份。原有未接入回调且未登记工作的独立宿主仍按原计划执行。

- 用 `record`，附 `expected_version=resume.cursor`。entry 含 `kind=work`、task、operation、status 和 source。probe 只可 dispatch，action 只可 release。source 使用宿主核实的 `user:引用`。status 为 active、paused 或 closed，可用 exclude 说明排除项。程序以计划、动作、任务 ID、依赖和允许的执行者约束派发。文字限制由主控和执行者遵守。停止条件取任务原本的 expected。
- 已有输入回调时，新激活需要当前实施请求的 `request=resume.request.ref`。每个引用只可对同一任务激活一次。不得根据模型回复、提案或子代理结论签发。宿主未登记的动作默认不启动。受管接续可沿用该工作，进度提问、讨论、暂停与拟方案期间不启动新动作。受管派发、签发和执行预约各自重新核查。核验与接收在途回执照常。收到暂停时，宿主核对具体对象并登记 paused，外部进程停止须另取回执。
- `amend` 接收 expected_version、plan、reason。探针可用 inputs 记录具名输入版本。更新证据、判据、方法或前提时，只使受影响的任务和依赖项失效。不得借此更改动作、扩大执行者或清除在途和已签发订单。大范围重设沿用 revise。
- 交班中的在途单保留原 attempt，标为 reconciling。核实原线程后用 `reconcile` 传 task、attempt 和最新完整 snapshot。已显式开启 `--ingest-bound` 的观察器仅对可确认的原委派自动核对。身份不明时不重派。接管本身不能代替独立核验。日常只读监控不会自动开启此选项。
