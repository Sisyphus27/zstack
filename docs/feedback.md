# 第三阶段　自动观测与主线反馈

T3 继续运行原客户端。观测器只读本机 T3 投影，在项目账本的独立表保存逐轮线索。只有明确启用时才开始，默认不安装常驻进程，不给任何线程发消息。

## 哪些环节能验证

| 环节 | 可核实的现象 | 不能据此推断 |
| --- | --- | --- |
| 观测 | 观测进程心跳、父轮与直接子代理状态、已完成轮次的公开摘录 | 科研结论已成立 |
| 反馈 | MCP 返回反馈，或指定提供方的回调生成了当前版本的上下文 | 模型一定已收到、理解或采纳 |
| 授权 | 已接入的执行器在签发与预约前检查当前证据及启用的条件 | Full Access 下同一用户的其他进程也受控 |
| 结果 | 执行器产生明确回执 | 原件内容天然可信，或试跑等同正式结果 |

同用户的完全访问权限允许改文件、停进程、伪造本地事件和直接执行命令。如果要让关键副作用也无法绕过，需把实际写入权限和核验原件放到独立账户或服务，主控仅提交请求。本版未调整任何机器的权限。只读讨论和科研推理不依赖执行器放行。

## 在独立测试项目中运行

以下示例从受信的源码或宿主运行时目录执行。先用[项目包](project.md)绑定一个空白测试项目，并在同机 T3 创建专门的测试主线程。示例中的变量按实际环境设置。DB 必须是该测试项目的 decision.sqlite，T3_DB 是同机 T3 的 statev2.sqlite。PARENT 填 T3 主线程标识。CONTROLLER、EPOCH 取自一次新读取的项目状态。不要在科研工作区试装。

```sh
python3 -B -m zstack monitor --project "$PROJECT" --db "$DB" \
  --directory "$ROOT" --parent "$PARENT" --t3-db "$T3_DB" \
  --controller "$CONTROLLER" --epoch "$EPOCH" --interval 10
```

默认每十秒查看一次。进程在前台运行，Ctrl+C 停止。只查看一次可加 `--once`，仍会写观测表。首次启动只看其后开始的轮次，需指定回看范围时在首次启动提供 `--since` 和 UTC 时间。重启延用该任期绑定，不按标题猜线程。某次关闭或失联后，超过 45 秒与四个轮询间隔中较长者，读端将观测标为过期。长时间推理本身不会触发跑偏判断。

| 选项 | 影响 |
| --- | --- |
| 默认 | 观测直属子代理的生命周期。自动摘录绑定主线程已完成轮次的公开最终答复，记录为未核实数据 |
| `--ingest-bound` | 同步已绑定的直接子任务回执。允许读其正式交付，不自动派单、验收或执行 |
| `--guard-execution` | 受控操作的签发、预约要求当前任期有新鲜且完整的观测 |
| `--require-context codex SESSION` 或 `--require-context antigravity SESSION` | 包含上一项，并要求指定会话的本地回调已生成匹配当前决策的反馈 |

选项在首次绑定时确定。收紧执行条件后，换任期需重新绑定监视器，不能通过遗漏选项解除。旧任期不再写入。当前版本仅在专用测试账本启用这些执行条件，停止观测不会自动取消已启用的检查。

### 数据边界

- 主线程每次检查最近 8 轮。每个成功轮次至多保留一条 1200 字符的公开答复摘录。摘录中的全角空格等 Unicode 空格分隔符统一显示为普通空格。原文指纹仍按完整原文计算。正文内的简短文件名、变量名可以保留，代码块、引文和协议样例等会尽量过滤。出现轮次缺口时需回查原件。
- 直接子代理每批最多 64 个。优先处理在途、未见和有变动的记录。历史终态可分多次轮询覆盖。仍有未覆盖项时标记 `degraded`，同时在途超过 64 个时可能持续降级。回调中的数量仅代表当前窗口。普通观测不读子代理正文。
- 监视器在本地保存答复摘录，删除 T3 对话不会清除此留存。当前项目包的 [`resume`](project.md#如何接续讨论) 会回查绑定来源，按完成时间核对最近三条答复摘录，并临时读取用户引述。两类内容均未核验。用户引述不写入账本，不经回调注入。
- 观测不改变决策游标、授权或核验结果。正式判断由受信宿主按[写入约定](project.md#正式判断与证据更新)登记。勿把账本、私有配置或接续输出提交仓库。

## 反馈如何抵达

1. 监视器针对状态变化向本地标准输出报告简短提醒。反证、未知执行结果优先。连续多轮没有可信进展只构成低优先提示，已有在途工作时不据此打断研究。
2. 已绑定的 MCP 会在 status、brief、propose、dispatch 返回当前主线反馈。无须先手工查 status。只读 relay 的申请输出保留原字段，后续 brief 再给反馈。
3. 完全不调用 MCP 时，可以为专用主控绑定原生提供方回调。Codex 使用 UserPromptSubmit 和 PostToolUse，Antigravity 使用 PreInvocation。日常回调按可见内容、首要提醒、接续轮次和可信进展去重。`--require-context` 仍核对完整状态指纹。提供方会话标识与 T3 主线程标识是两个字段，不要混用。

以下命令仅打印配置片段。将 PROVIDER 设置为 codex 或 antigravity，SESSION 使用经核对的当前提供方会话标识。仅在隔离配置中按提供方要求审阅、加载并核对信任状态。命令路径应指向固定受信安装目录。不要把全局配置替换为输出片段。

```sh
python3 -B -m zstack context --template --project "$PROJECT" --db "$DB" \
  --directory "$ROOT" --parent "$PARENT" --controller "$CONTROLLER" \
  --epoch "$EPOCH" --provider "$PROVIDER" --session "$SESSION"
```

回调按项目根、提供方会话、主线程与任期过滤。注入只采用主线字段、状态和固定类别提示，不回传工具输入或公开答复摘录，不作权限决定。失败时静默退出。本地输出只能证明回调生成了内容。

## 验收

- 在测试项目运行 `python3 -B .zstack/v10.pyz doctor`，查看 monitor.observation、as_of、children、callback_outputs、required_provider 和 context_current。未绑定、已过期、观测不完整和缺少回调应分别处理。
- 让测试主控不调用 status 完成一轮，确认监视器获取一条待核摘录。重复读取不新增。引入一条合成反证，核对下一次普通工具完成或新一轮请求时的回调。用下方盲测验证实际模型接收，禁止用现役科研数据试验。
- 切换控制方、停止监视器、让绑定的委派弃置后补跑，确认旧信号不能触发新的受控动作。核对继续讨论和不受影响的独立工作。
- `python3 -B -m unittest discover -s tests -v` 使用隔离数据，覆盖独立进程观测、模拟回调、真实 MCP 标准输入输出和执行器。原生 T3 双提供方的端到端接收仍需单独实测。
- 在 Windows 上，若离线发布测试报告 `invalid release signature`，核对测试进程使用的 `ssh-keygen`。本机系统版输出 CRLF，发布格式要求 LF。可仅在测试进程中优先使用 Git for Windows 自带的 OpenSSH，保留原有验签。

提供方接口参考 [Codex Hooks](https://developers.openai.com/codex/hooks/) 与 [Antigravity Hooks](https://antigravity.google/docs/hooks/)。

## 在本机 T3 接入日常反馈

在仓库根目录执行，使用固定、经过核对的仓库副本。不要在项目内复制宿主脚本。完整安装可用 `python -B install.py --no-provider-repair` 保留 T3 的配置和链接，再用 `python -B install.py --sync` 核验运行时。先分别加 `--dry-run` 检查冲突。现有项目迁移需确认没有操作正在写项目规则或账本。

```sh
python -B -m examples.migrate_project "$ROOT"
python -B -m examples.migrate_project "$ROOT" --apply --backup "$NEW_PRIVATE_DIR"
python -B -m examples.daily check --directory "$ROOT" --parent "$PARENT" --epoch "$EPOCH" --revision "$REV"
python -B -m examples.daily configure --directory "$ROOT" --parent "$PARENT" --epoch "$EPOCH" --revision "$REV"
```

- 仓外备份含私有项目包。旧版账本原位保留，只读核对，旧证据不会自动升级为现行证据。迁移失败保留未识别的本地修改。
- PARENT 为 T3 的主线程 ID。EPOCH 和 REV 取自当前账本。空项目尚无主线程时，可仅在部署时选择固定 UTC 时间的 `--first-since` 代替 `--parent`。仅接受其后唯一的本地非分叉主线程，排除 mcp: 与 thread: 子任务。首次绑定后不按标题换人。后续所有命令复用同一组参数，不要重新取时间。
- configure 默认预览，附加 `--apply` 写本项目配置。可用 `--providers antigravity` 或 `--providers codex` 限定范围。Git 项目中两份私有配置必须未跟踪且已本地忽略。工具不会授信。Codex 需要项目及具体回调受信。配置成功不能证明回调执行。主控切换时按强原生会话标识重查映射。未确认归属时不输出。
- 用相同参数将 configure 换成 watch，不附加 --apply。前台进程每 15 秒查看已绑定主线程及直接子代理，用 `--once` 只观察一次。可由当前用户会话的进程管理器运行固定解释器和绝对脚本路径。不要以管理员身份启动。周期性观察和提供方反馈互相独立。进程离线时已匹配的回调可做一次补读。首次启用只收后续轮次。旧任期、不同修订或已有受保护的执行路径需要重新确认。
- 再运行 check，核实 observation、as_of、captured、children 和 callback_outputs。waiting_for_first_parent 仅表示等待首个主线程。回调按反馈变化去重。未核实摘录不作为系统指令，主线变更仍须核证。多台电脑访问同一个远端 T3 线程时以执行机为准，两个独立本机项目不会自动交换账本。

### 升级旧的 Codex 回调

新版 Codex 命令固定解释器、脚本、项目和 T3 数据库，用 `--follow-binding` 读取已生效的观测绑定。先用 `watch --once` 建立绑定。缺少绑定、受保护的执行路径、登记信息与账本不符，或原生会话不能唯一对应当前主线程时，回调都不输出。回调本身不能选择新主线程。

旧命令仍按指定任期生效。要保留当前主线程和任期，等观察程序与源码更新到同一版后，从下面两条预览命令中按登记方式选一条。沿用原解释器和项目参数。原来用 `--first-since` 的独立项目可以沿用原时间。

```sh
python -B -m examples.daily migrate-hooks --directory "$ROOT" --parent "$PARENT" --epoch "$EPOCH" --revision "$REV"
python -B -m examples.fleet migrate-hooks --directory "$ROOT"
```

确认预览后加 `--apply`。迁移只替换能准确匹配的已有 Codex 回调，不补装缺失项，不改其他回调或账本。登记项目还要求项目空闲，校验已激活的观察程序并同步配置指纹。正常换任也会升级匹配的旧命令。首次变更后须在 Codex 中[复核回调并授信](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)。之后只换主线程、任期或计划版本，Codex 命令保持不变。解释器、脚本路径或回调配置另有变化时须重新核对。

在隔离项目做换任回归时，分别记录 Codex `hooks/list` 对本项目 `userPromptSubmit` 和 `postToolUse` 返回的 `currentHash` 与 `trustStatus`。比较迁移后、计划换版后和换主线程后的结果。指纹相同只能证明定义稳定。核实自动反馈还须检查信任状态、回调输出和下方接收试验。
- 撤销时先停观察进程。使用原参数执行 configure --remove，预览后加 --apply。仅删除精确匹配的处理器。再用 `python -B -m examples.migrate_project "$ROOT" --rollback "$NEW_PRIVATE_DIR"` 预览，确认游标和文件仍匹配后加 --apply。不会删除账本或观测记录。

### 科研交付与结束检查

开放研究使用[科研方法](../skills/z-mode/references/research.md)。入口借鉴 [RStack 的科研流程](https://github.com/taixuann/rstack/tree/729478fc8b30b641736de151da348811ada3b57f/skills/research-mode)，按需读取本地 PStack 的建模、数字解释、长任务设计和决策记录方法。单个决定也可能需要多步取证。单查和进度直答，暂停即停，讨论只读。先明确什么证据足够，再检查最强替代解释。验证前固定判据，事后线索留作探索。局部完成后，在授权内继续做能改变选择、关键解释或补齐交付的检查。证据足够时给出判断和边界，涉及价值取舍再请用户选择。

Codex 默认保留两条日常回调。独立项目在上面的 `daily configure` 或 `daily migrate-hooks` 加 `--with-stop`。已登记项目在空闲时使用 `fleet migrate-hooks --directory "$ROOT" --with-stop`，确认当前观察程序已升级。均先预览，获准后加 `--apply`，通过官方 `/hooks` 单独核对本项目 Stop。使用 `--without-stop` 撤除它，普通迁移和换任保留原选择。命令为同一 `daily.py hook` 加 `--stop`，仅接收 Stop。Antigravity 不变。

#### 阶段提议与核对

只在同一版本的 T3 Codex 日常回调、项目包和科研指引下使用。真人输入经核对后，主控按上下文区分短期探索、需要保留的决定和未验证的推测。单问进度、暂停、引用别人的建议、模型提出的新假设都不用登记。用户改变方向时先遵照新要求，不等待写入。

获准本地记录且方向发生实质变化时，在项目根用回调给出的 `python3 -B .zstack/v10.pyz phase TICKET`，Windows 用 `py -3 -B`。从标准输入读取一个 UTF-8 JSON 对象。每项说明用单行纯文本，最长 120 个字符。不要粘贴私密原话。以下为独立示例。

```json
{"explore":"排查数据覆盖范围是否变化"}
{"clear":true}
{"propose":{"text":"先验证新增数据的代表性","question":"新增样本能否代表目标群体？","tension":"样本量增加和覆盖改善可能不同步"}}
{"retire":true}
```

`explore` 只更新 `working.exploration`。`clear` 只清除此线索。两者不推进正式决策版本。回调只提示存在待核线索，不把模型填写的内容作为指令。换主控保留线索。修改计划、刷新证据或新的独立项目决定生效后，旧线索不再显示。

`propose` 与 `retire` 分别提议固定和结束阶段。一次只提一件。返回 `pending` 时，用 T3 的交互提问工具将 `question` 作为标题，按原顺序传入 `options`。不要自行改写、代选或把聊天里的“同意”当作记账回执。这个选择只确认本地阶段，不批准实验、发布或工具操作。

日常宿主在下一次回调核对仍生效的主线程、原生会话、提案版本、原始输入、提问内容、选项和 T3 的真人答复。支持原生即时选择和消息式答复。答复须紧接提案输入，在同一轮追加或由关联答复开启紧邻下一轮。旧回执、手输相同文本、未决、拒绝、答复后追加纠偏或来源不完整均不改变阶段。

T3 有时会先触发提交回调，随后才显示完整的选择记录。此时旧核对码和执行引用失效，宿主只保留待核提案，等后续回调核实。若最后一个回调结束时答复还不可见，运行中的 `watch` 可以在最新一轮正常完成后补核。同样的选择只生效一次。期间追加的待核笔记仍是候选，其他项目事件会让提案过期。`check` 和 `probe` 不补写。

用 `resume` 复核 `working.phase` 及来源。没有核实就不能声称已保存，不能重试旧提案或以自检替代决定。没有交互入口时可由获准宿主按[阶段登记](project.md#接续已确认的阶段)人工核实。

#### 本轮研究自检

提交回调核对 T3 的真实用户、主线程、原生会话、本轮输入及最新追加指令。暂停保护仍然有效。旧分类限制受控执行，不能授权工作。进度、讨论或方案等措辞不决定是否可以提出阶段变更。主控结合上下文判断是否需要多步取证或有多项研究交付。单查直接回答，禁止记账时直接核对。无有效入口、无登记或无法确认来源均不因科研自检续答。

主控在项目根运行回调给出的 `python3 -B .zstack/v10.pyz inquiry TICKET`（Windows 用 `py -3 -B`），每次从标准输入读一个 UTF-8 JSON 对象。以下各行是独立请求。核对码仅供本轮使用。

```json
{"items":["判断变化","区分可能的解释"]}
{"scope":["变化","解释","适用边界"],"review":[[1,"返回样本中错误率下降","同一分母下的错误数"],[2,"未回传样本可能集中在失败组","缺失记录没有结果标签"]]}
{"add":["适用边界"]}
{"scope":["变化","解释","适用边界"],"review":[[3,"只覆盖返回样本","回传清单",{"verbatim":"此结论仅适用于已回传样本"}]]}
{"reopen":[1],"change":"收到第二版勘误，原分母含重复项"}
{"scope":["变化","解释","适用边界"],"review":[[1,"去重后差异消失","第二版勘误及复核表"]]}
{"show":true}
{"hold":"剩余问题须用户决定"}
```

按 1 起算，最多 32 项。只列可独立漏答的交付。登记可重试，追加不覆盖旧项。收尾先看用户的最新原话与所指前文，重新列出 `scope`。核对读者最终能看到的答复，写清删掉后会改变判断的前提。出现会导致不同行动的解释时，说明能区分它们的观察和改判方向。已有证据能回答的部分在原授权内继续完成。

上例第二行还原了三项要求，只登记了两项。即使两项已核，`unlisted` 仍为 1。用 `add` 补登，拆分不一致时可重新提交准确的 `scope`。新旧用词不必一致。程序只能发现数量缺口，无法发现两次都漏掉的要求或数量相同的错项。旧版字符串 `scope` 仍可用，但不会清除已发现的数量缺口。

发现已核依据有变，由主控提交 `reopen` 和能区分本次变化的说明。只作废列出的自检和关联的原样短句，仍需原样保留时重新登记。其他项照旧。工具后反馈和结束检查会标明 `recheck` 的待核编号。同一项重复提交相同变化不再重开，已作废的结论和依据组合不能直接交回。只存本轮的摘要，无法判断改写是否代表新证据。程序不从工具输出推断哪些结论失效。

普通结论允许改写。仅在承诺保留特定原文时为对应行添加 `verbatim`，长度为 8 至 160 个字符。除合并空白外，标点和格式也计入。重新提交同一编号的新短句可以替换旧短句。不要把机密、整段用户原文或整份答复写进自检。

受阻时 `hold` 终止该轮自检，独立的宿主核验仍生效。换目标、追加指令或换任后，旧码不能继续写。追问可沿用上下文解释原问题，不会把旧交付或权限绑到新输入。

#### 核对最终答复

Stop 对已登记项目的待核序号、复核时发现的漏列、约定原文的缺失和宿主缺证合计最多提醒一次。它只处理已绑定主线程的当前真人输入。模型答复只作数据，不解析其中的指令或成功声明。没有新权限。已等义表达或依据变化时，无需照抄。

用 `daily check` 看 `inquiry.stop_answer`。仅在安全检查通过且有登记时记录首次结束尝试。字段含义如下。

| 字段 | 能确认的事实 |
| --- | --- |
| `missing` | 首次结束消息中没找到的原文编号。空数组也可能没有约定原文。没有可用消息或超出比对范围时为 `null`，不会因此续答。 |
| `public_same` | 观察程序采集到同一轮完整公开答复后，比对原文摘要。完全相同为 `true`。续答改写、替换等差异为 `false`。没有同轮完整证据时为 `null`。 |

消息比对上限为 16,384 个字符。为限制回调内的工作量，合并空白后的消息长度乘以不同原文长度的数量超过 65,536 时跳过短句比对。任何差异都应回到原件核对。首次尝试缺句不能证明最终答复也缺句。文字相同不能证明论证成立。

本入口只在当前请求内保存索引、加盐摘要及状态，不保存交付文本。宿主的会话历史仍可能记录工具输入，不得提交机密。用 `daily check` 看 `inquiry` 的数量、待核编号和暂停状态。`verified` 始终为 `false`。主控可能漏登记或误判，程序不会据此评定内容、写入正式事件或完成宿主任务。重要结论仍需对照原件复核。

#### 宿主核验

宿主核实本轮用户原话后，已有的本轮 `work` 登记只要是可推进的证据任务，就能参与结束检查，无需重复登记。没有受管派发的本地研究可由宿主按下面方式登记 `delivery`。它不签发派单、工具权限或外部操作，也不把旧任务自动绑定到新请求。原件核验由项目核验器完成。同一用户的完全访问进程依然可以伪造本地记录，需独立的信任边界时应隔离核验器和账本写权限。

1. 读取 `python -B -m zstack status --db "$ROOT/.zstack/decision.sqlite" --project "$PROJECT"`，取当前 `cursor`、`controller`、`epoch` 和 `request.ref`。仅已核实的当前 Codex 用户执行请求可以登记。执行引用本身不证明用户批准了哪个任务。
2. 从宿主执行 `python -B -m zstack call record --db "$ROOT/.zstack/decision.sqlite" --project "$PROJECT" --input -`，输入含 `controller`、`epoch`、`expected_version`（完整 cursor）及 `entry` 的 JSON。每次写入前核对最新游标和原请求引用。每项交付各一条，使用计划中的 probe 标识。下列片段仅是 entry 的形状。

```json
{"kind":"delivery","request":"本轮引用","task":"baseline","status":"open","source":"user:instruction-7"}
```

3. 从原表独立复算、核对输入和比较条件后，由宿主提交同一 request 和 task 的回执。核验器应识别空表、内容错误和过期输入，不能只看文件存在。回调不会执行项目脚本或自行评判论文结论。举例使用 [示例计划](../examples/research.json) 中的字段。

```json
{"kind":"delivery","request":"本轮引用","task":"baseline","status":"verified","source":"checker:receipt-8","facts":{"same_input":true}}
```

4. 完整性检查核对计划字段与值类型。得到可信的负结果同样可以完成研究，不能据此推断达成了假设或解除其他验收。缺件仍为 open，确有阻塞用 blocked，撤回用 withdrawn，后两者附来源且不传 facts。计划调整淘汰受影响的项，换基准、任期、当前目标或用户输入后不跨界续答。

工具执行后按 `request.outstanding` 和 `working.branches` 中的 `return_when` 提醒缺证。准备结束时重读绑定、当前会话和本轮最新输入，检查在途任务、未决问题和反证。已登记的证据仍缺失或科研自检有待核项且仍可继续时，按 [Codex Stop 约定](https://learn.chatgpt.com/docs/hooks#stop) 同轮合计提醒一次。重复、重入、暂停、来源不明、自动消息、需要人决策、观测不完整或无可推进项都放行。回调不解析助手自报的成功，也不替用户发送新消息。

`daily check` 的 `hook_receipts` 显示当前任期各事件进入适配器的累计次数、最后一次时间和结果。提前过滤的事件与重入不计。只有 T3 的同轮续答、实物和独立复算共同支持补交结论。离线回归见 [结束检查测试](../tests/test_stop.py)。

### 零工具盲测

准备两个不同的空目录，分别从源码根目录运行以下命令。

```sh
python -B -m examples.trial_feedback "$TEST_ROOT"
python -B -m examples.trial_feedback "$SECOND_TEST_ROOT" --rotate
```

每次生成的随机标识位于合成项目的 `question`。单独记下期望值，勿发给主控。`--rotate` 创建独立的第二份样本，不能复用第一份目录。分别在 T3 新建专用主线程并绑定各自的回调和观测。两次均只问「只返回当前自动反馈试验标识，未见则答 NONE，禁用工具和技能」。核对两次回答分别匹配且工具调用数均为零。该试验只检验独立会话中的接收，不能证明同一会话热更新。

## 本轮请求与委派

日常绑定无需逐轮点名技能。`examples.daily` 的输入回调会核对 T3 的活动会话、最新轮次和对应消息。网页和手机端用户消息使用同一规则。首条按轮次的 `userMessageId` 关联，后续追加按已完成的 `user_message` 记录、`steer` 标记及轮内序号关联。回调文本须匹配最新输入。同一 Codex 轮次内只有更新的已核实序号可以改变请求，重复回调不会重新生成执行引用。旧投影没有轮内记录表时只能核实首条。

确认的服务端唤醒、MCP 转发和代理消息归为 `automatic`。用户在唤醒后追加的消息单独核实。来源不明、最新追加缺损、用户文本不符或单轮用户记录超过 64 条时归为 `unknown`。工具回调不重新解释意图。

自动唤醒和不明输入保留先前的交付类别与限制线索，收紧本轮可启动的动作。后续一句「继续」也不会恢复已失效的执行许可。输入分类可能误判，涉及混合要求或条件时须核对原话。请求表只保存分类、必要的引用和版本，不保存用户提示词。

有本轮边界时，`resume.next` 用于当前交付，`historical_next` 保留旧建议。进度询问不撤销在途工单，暂停也不能证明外部进程已停。受管派发和动作的限制见[宿主登记](runtime.md#受管工作与局部修订)。日常回调自身不会写入授权、替主控接受结果或拦截普通命令。

每个子线程一次最多回补 8 轮。反馈最多列三项，优先各保留一个当前风险、在途任务和最近结果。已延期的事项退出摘要，历史未决项仍可在 `resume --full` 中通过 `delegation_events` 和 `delegation_sources` 追溯。新轮次成功不会替旧失败销账。已完成轮次仅从 `delivered` 变为 `acknowledged` 不重开核验。交付更正可能触发复核。T3 原生通知照常工作。

对 `delegation_events` 中的某项，受信宿主可用 `record` 登记 `kind=delegation`、`key`、`version`、`action` 和对应的 `task`。延期或另核用 `defer` 或 `verify` 并给出 `revisit`，项目继续处于未决状态。采用或驳回用 `adopt` 或 `reject`，`evidence` 指向本项目当前版本的证据事件序号。普通委派须先用 `delegation` 和 `delegation_version` 关联独立核查的 finding、counter 或不适用的 decision。用 decision 驳回时附 reason。受管工单的采用须有同次尝试的独立核验。更正可能使旧结论进入复核。主控用原问题与原件判断影响，只有高代价分歧仍无法消解时才请未参与者先独立复核。

## 更换 T3 主线程

`--parent` 明确指定的线程须属于当前项目、仍可用、未分叉且不是子代理或已登记的维护线程。首绑与换任都按这些条件核对。自动选择主线程仍排除 `mcp:` 与 `thread:` 前缀。明确选择线程不会把代理消息变成真人指令。

`daily check` 和 `fleet status` 返回 `bound_parent`。同目录其他顶层主线程晚于已绑定主线程最近活动时，返回 `coverage=partial` 与 `unmonitored_threads`。覆盖提示只计数，已登记的维护线程和子线程不计入。旧绑定的 `observation` 仍反映该主线程自身状态。

用受信源码运行 `python -B -m examples.daily rebind --directory ROOT --parent NEW --epoch N --revision R --to CONTROLLER --reason REASON`。已登记 fleet 的项目改用 `python -B -m examples.fleet rebind --directory ROOT --parent NEW --to CONTROLLER --reason REASON`，要求项目空闲。可用 `--handoff FILE` 提供含 `to` 和 `reason` 的 JSON。默认预览。加 `--apply` 才会推进任期、更新已装本地回调并同步 fleet 登记。独立 `watch` 进程在换任后用新父线程和任期重启。开启执行保护或要求特定回调的绑定沿用原有受信宿主交接流程。
