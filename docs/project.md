# 项目接续

项目包在首次激活时把初始计划和证据写入项目的 `.zstack/decision.sqlite`。请让[受信宿主](runtime.md)与项目入口使用同一份账本。接续不依赖常驻服务，也不自动启用工单或执行器。ZIP 仍含初始快照，不用作后续版本的证据。

## 准备项目包

在受控目录中准备 UTF-8 编码的 `project.json`。下例只使用虚构的文档检索任务。外层 `project` 必须与目标目录名一致，`task` 指定默认任务。普通任务不需要 `comparison` 和 `definitions`。也可用 `examples/research.json` 作为下方 `plan` 的值，将 `task` 改为 `sensitivity`，其余字段按项目填写。

```json
{
  "project": "catalog",
  "task": "compare",
  "focus": "检查同义词对首条检索结果的影响",
  "evidence": {"sample": "synthetic"},
  "plan": {
    "goal": "改进文档检索",
    "question": "加入同义词后，首条结果是否变化？",
    "scope": "仅讨论合成样例",
    "hypotheses": {"ranking": "同义词能改变首条结果"},
    "definitions": {
      "keyword": {"meaning": "关键词匹配", "availability": "online", "source": "检索接口"},
      "review": {"meaning": "事后人工复核", "availability": "offline", "source": "审核表"}
    },
    "tasks": [{
      "id": "compare",
      "kind": "probe",
      "title": "对比首条结果",
      "hypothesis": "ranking",
      "expected": "相同查询输入下首条结果变化的次数",
      "requires": [],
      "workers": ["reviewer"],
      "checks": {"changed": ["gt", 0]},
      "comparison": {"field": "baseline", "candidates": ["keyword", "review"]},
      "if_held": "哪些查询实际触发了同义词匹配？"
    }]
  }
}
```

以下命令从源码根目录执行，假设仓库的上级目录已有 `private/project.json` 和待绑定的 `private/catalog/`。Python 3.9 及以上可用，Windows 可把 `python` 换成 `py -3`，macOS 可换成 `python3`。输出文件名须未被占用。

```sh
python -B -m examples.bundle ../private/project.json --activate ../private/catalog
```

如只需构建包，将 `--activate ../private/catalog` 换成未占用的输出路径，例如 `../private/catalog.zip`。

包内的 `project.json` 为明文，包本身可执行。只分发给获准访问该项目的人，并在执行前核对来源。激活时创建 `.zstack/`、忽略规则、`v10.pyz`、状态库和项目设置。激活程序在 `AGENTS.md` 和 `GEMINI.md` 末尾追加有边界标记的指引，保留现有内容。发现其他版本的状态目录时拒绝覆盖。独立运行时安装不会升级已经嵌入的项目包。

### 研究分工

Codex 项目的 `AGENTS.md` 受管段说明主控如何为研究取舍负责。先明确要交付的决定和什么证据会改变它。用户已明确授权且仍有效时，主控交给同机原生只读助手一个能独立解决、足以改变决定的问题，说明目标、原件、范围与判据。主控同时查另一条依据。

- **独立核查**交给未参与者，不透露预期答案。仅获准核对原件时，任务到核对为止。
- **获准探索**时，助手可以自选方法、提出方案、检验反例。主控查证关键前提，复用可靠结果。意见冲突时找能区分两方的证据。原方案被推翻且目标仍可推进时，组织检验替代方案。

用户改题时保留适用证据，只重查受影响的部分。单查、没有独立增量、同一项已在途或授权不明时不新派，撤回即停。给出有依据的选择、代价和局限。需要用户取舍或确实无法推进时说明原因。

授权规定允许做什么。若希望主控持续组织，可由用户明确约定适用阶段、权限和职责。以下是一段可选的项目约定，安装程序不会代写或推断用户同意。

> 本项目这段研究请你持续担任主控，负责方向、分工和最终决定。仅授权同机 Codex 原生只读助手使用项目允许的材料。遇到足以影响选择的独立问题，主动交给助手负责，让它自选方法，提出并检验方案或质疑现有假设。独立核查交未参与者，不给倾向。你同步核另一条依据，核实关键证据、处理分歧，已有可靠结果就复用。原方向不成立而目标未完成时继续找替代。改题只重分受影响部分，不等我催。单查、没有独立增量或已有同一项在途就自行处理。缩小范围或叫停立即遵从。

仅在用户明确选择持久化时，将约定保存在该项目受管段外。仅在本次对话里授权的范围不得从旧回执、自动转述或历史阶段恢复。项目入口不覆盖更窄的当前指令，也不改变 Gemini 的委派方式。主控仍可能漏判。检查实际执行时请按所属主轮核对[助手回传](feedback.md#数据边界)和主控引用的原件。

## 验证入口

在目标根目录运行。下例中的任务和方法名称来自上面的配置。

```sh
python -B .zstack/v10.pyz doctor
python -B .zstack/v10.pyz resume
python -B .zstack/v10.pyz resume --full
python -B .zstack/v10.pyz brief compare
python -B .zstack/v10.pyz check keyword
python -B .zstack/v10.pyz check review
```

- `doctor` 显示版本、入口标记、已绑定的 T3 主线程、方法资格和讨论记录的读取状态。能读取讨论库不代表已经存在有效交接。
- `resume` 返回项目重点、当前任务、证据和讨论记录。有观测时默认精简委派明细。`resume --full` 补列待核事件、来源、已退役的尝试及当前子代理窗口，方便追溯。`brief` 可选择另一核验任务。
- `check keyword` 应返回 0，`check review` 应返回 2。检查仅判断方法能否作为在线对照，不授予执行权限。
- 方法的 `availability` 可取 `online`、`offline`、`unknown`。只有候选集合中标为 `online` 的方法合格。报告与独立核验中的对照字段必须一致，其他判据仍需满足。来源和分类的真实性由项目负责人核对。

## 如何接续讨论

主控换人或会话重启后，先读一次 `resume`。给用户的答复直接回答当前问题，省略所有交接协议。单项询问无需逐项复述账本。

有[观测绑定](feedback.md)时先看 `working`。核对 `question` 和本轮边界 `boundary`，再看最多四个分支的 `impact`（关联假设）和 `return_when`（应带回的证据）。老项目尚无证据快照且没有在途分支时，首版计划中的原选任务可标为 `historical`，仅供追溯。`plan_superseded=true` 提示初版静态计划待刷新，此时先读 `prior_focus` 与 `latest_project_decision`。`delegates` 最多列出三项相关委派。`managed_unresolved` 统计有工单绑定的待核项，`unmanaged_observed` 按活跃、失败或未明、结束统计普通子代理观测。`unresolved` 保留历史总数。以 `risk_refs`、`decisions` 指向的反证和决策核对原件。

仅在本机项目根目录运行当前 `.zstack/v10.pyz resume`（含 `--full`）时，项目包才按绑定回查 T3 主线程。它从成功轮次提取最多四条网页或手机端用户引述，按轮次和轮内序号从新到旧排列。同一轮可以包含首条和多次追加，跳过自动唤醒和常见的简短接续请求。超过 480 字符的引述保留首尾并标明省略。`working.inputs` 标记 `verified=false`，可用于找回用户修正，不能作为新授权。用户引述不写入项目账本，也不经 `brief`、`--archive` 或提供方回调返回。输出可能含私有内容，请勿公开。

同时检查 `working.source_status`。若为 `incomplete`，部分来源无法核实。若为 `unavailable`，无法回查。即使为 `ok`，可见内容也只覆盖有限样本。回查时，缺少原文指纹或与现有原文不符的答复摘录会被隐藏。

| 信息 | 返回字段 |
| --- | --- |
| 目标、问题、范围、局部工作为何重要 | goal、question、scope、focus、hypothesis、expected、supports |
| 当前快照、项目判断、证据来源与影响 | evidence、evidence_source、findings、decisions、impact |
| 尚未解决的反证、待决问题及下一步 | counters、late_counters、decisions_needed、next |
| 任务全貌 | tasks、running、check、blocked、pending、available、parked |
| 已签发未预约、已执行与回执不明 | issued、executions、uncertain |
| 主控、换人原因与版本 | controller、handoff、cursor |
| 待核讨论 | candidates、candidate_review、journal |

执行回执中的 `context` 由宿主提供，例如 offline、trial 或 production。未注明时为 unspecified，不能据此宣称上线或取得收益。已完成操作后出现反证时，仍保留此前回执并标记依赖问题。

### 接续已确认的阶段

项目的长期目标和初始问题保留在 `goal` 与 `question`。如果 `resume` 提供 `working.phase`，先用 `source` 核对原件。按用户最新要求决定是否沿用。临时讨论不改变项目方向。用户明确改题时立即按新目标回答，未经授权不写入账本。没有阶段记录时核对项目原件，不从历史讨论次数推测共识。

在已绑定的 T3 Codex 主线程，主控结合前文判断用户要临时探索、固定一个阶段，还是结束阶段。若本轮允许本地记录，使用[阶段提议与核对](feedback.md#阶段提议与核对)。`working.exploration` 只保留最近一条探索线索。换主控后可据来源复核。它不改变阶段、反证或执行权限。

只有在用户已确认阶段且允许记账时，受信宿主才可登记。T3 宿主核对原生选择后，沿用下文 `call record` 的版本和决策校验。其他受信宿主也可以直接提交核实过的决定。以下为一条合成的 `entry`。用最新的项目游标提交。宿主负责核实 `user:` 引用，前缀本身不证明用户已同意。

```json
{
  "kind": "decision",
  "source": "user:catalog-note-8",
  "text": "先核对同义词对短查询的影响",
  "phase": {
    "question": "变化来自新召回的文档还是旧文档的重排？",
    "tension": "只看首条命中率无法区分这两种原因"
  },
  "impact": "决定是否调整扩展策略",
  "next": "核对相同查询下召回集合的差异"
}
```

`phase.question` 和 `phase.tension` 各最多 512 字符。一条独立的项目决策只能登记一个阶段。候选、任务决定、委派处置及自检不能登记或替换它。换主控保留阶段。新项目决策不带 `phase`、修改计划或更新证据快照后，旧阶段只留在历史中。继续适用时由宿主重新核实后登记。阶段记录不会更改计划、清除反证或授权派发。

### 待核候选

仅在有实质变化且获准记账时，由主控工具调用 `python -B .zstack/v10.pyz note -`，通过标准输入送入 UTF-8 JSON。使用最近一次读取的完整 `cursor` 作为 `expected_version`。下面用 Python 展示调用方式，用户不用粘贴交接数据。

```python
import json, subprocess, sys
cmd = [sys.executable, "-B", ".zstack/v10.pyz"]
status = json.loads(subprocess.check_output(cmd + ["resume"]))
entry = dict(finding="发现两份样本口径不同，待核对", next="查采样范围",
             task="compare", methods=["keyword"], source="table-2")
payload = dict(expected_version=status["cursor"], entry=entry)
subprocess.run(cmd + ["note", "-"], check=True,
               input=json.dumps(payload, ensure_ascii=False).encode("utf-8"))
```

`finding`、`next` 必填。无方法对照时省略 `methods`。多项对照用数组，每项须属于该任务的合格集合。成功只返回候选编号和未核验标志。每个任务在概览里显示最近一条候选，其余保存在历史中。候选不更改正式结论、下一步、核验结果、授权与执行状态。旧游标、错项目或多余字段会被拒绝。失败后先重读，避免覆盖别人的进展。只读讨论或没有可用写入工具时不写入，不在公开答复中粘贴机器协议。

### 正式判断与证据更新

受信宿主使用 `python -B -m zstack resume --json --project catalog --db <项目账本>` 读取当前版本。管理请求经 `call record` 或 `call update` 传入。两者都要求顶层的 controller、epoch、expected_version，来自同一次读取。写后核对回执中的新游标。示例依照上文的 status 构造管理输入。

```python
current = json.loads(subprocess.check_output(cmd + ["resume"]))
request = dict(controller=current["controller"], epoch=current["epoch"],
               expected_version=current["cursor"],
               entry=dict(kind="counter", task="compare", premise="两组输入应相同",
                          text="复核发现第二组缺少一行", source="table-2/row-4",
                          impact="不能归因于方法差异", next="核对缺失行来源"))
```

- `record` 的 entry.kind 支持 finding、decision、counter、question、resolve。必填 text、source、impact、next。task 可指定相关分支，省略时作用于全项目。可附 candidate 指向同一范围的待核编号，宿主须自行核对原件。
- counter 必填 premise。反证沿任务依赖阻止新派单、放行和启动，保留独立分支。resolve 须给出 target 序号与依据，解除反证须提供新来源。它不会把任务变为已核验。未决项不会被最近几条讨论挤出。换版后找不到原任务时，先核对其影响范围再继续放行。
- `update` 使用 task、source、evidence 替换快照，可传 focus。更换计划时一起提交 plan 和 reason。需先取得相应授权。受影响的在途、待核或已签发未完成工作存在时拒绝刷新。存在已核验依赖时须明确换版重新取证。失败会回滚，旧记录仍可通过 history 分页读取。独立 revise 未附快照时不再引用初始 ZIP 里的证据。
- 以上接口依赖宿主信任边界，controller 和 cursor 防止陈旧写入，不能替代系统权限。拥有文件系统完全访问权限的进程仍可绕开该接口。不能将项目账本同步机制理解为跨主机锁。

在项目根可直接运行 `python -B .zstack/v10.pyz update refresh.json`。JSON 提供 `expected_version`（从 `resume` 复制完整游标）、`task`、`source` 与 `evidence`。研究转向时一起提供 `plan`、`reason` 和新的 `focus`。更新计划会进入新任期，观察器需显式更新绑定。

### 旧版兼容

历史 `ZSTACK/3` 仅作只读候选。读取器识别同工作区主线程的成功轮次、公开最终答复末行及当时的方法资格。激活前创建的主线程需有激活后的轮次时间证据。旧记录中的 finding 与 next 各限 320 字符，method 只接受单个标识符。格式无效、历史断链或时间冲突会提示降级。无后续引用的尾部删除可能无法识别。旧回放只显示最近五条，正式账本独立保留。

旧项目可在隔离副本中通过 `python -B -m zstack.project doctor --archive <原项目包路径>` 或 `resume --archive <原项目包路径>` 只读检查。显示的是读取器版本。legacy-read-only 表示旧绑定，旧包不会自动升级，旧版静态证据不能充当新账本的现行证据。不要反复激活覆盖已有目录。不要复制正在使用的 SQLite 文件或跨主机合并活动账本。

## 撤回项目绑定

先确认没有活动作业。只移除两个入口文件中由 `<!-- zstack:project:v10 -->` 和 `<!-- /zstack:project:v10 -->` 标记的块，将项目的 `.zstack/` 移到受控归档位置。保留原有项目规则和未提交修改。撤回前应单独保存仍需保留的有效判断，项目包本身不含完整 T3 讨论历史。
