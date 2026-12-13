# ZStack V11

给 Codex 和使用同一 Codex 环境的 T3 用的科研与工程工作流。日常直接说需求。简单问题、单查进度和明确小改直接处理。需要主控时只加载一个 `$zstack`。**个人经验、任务状态和使用反馈都留在本机。**

## 怎么用

直接说“帮我查导入变慢的原因，先别改”即可。也可以在同一个入口点名方法。下面几种说法不需要另装技能或手动敲命令。

| 想做的事 | 在 T3 或 Codex 里说 |
|---|---|
| 看哪些地方可能被改坏 | `$zstack 用 blast-radius 看这次改分母会影响哪些报表，先别改。` |
| 接续、查历史依据 | `$zstack 用 recall 查导入器项目上次为什么放弃并发方案，核对当时的测量。` |
| 继续一件事 | `$zstack 用 session-pickup 接上次导入迁移，沿用已验收的样本，继续授权内的部分。` |
| 看懂后台进展 | `$zstack 用 ketchup 说清楚原问题、结果、影响和下一步。` |
| 复盘 | `$zstack 用 reflect 看这次为什么跑偏。如果之前也出现过，用 correct 找最早能避免它的地方。先只讨论。` |
| 选方法 | `$zstack 列出可用的 pstack 方法和适用场景。` |

方法名是 `$zstack` 内部的选择项。无需记住它们。直接说“这次只把标题改对”就不会因为提到代码而要求走完整流程。

## pstack 在哪里运行

- **选择流程。** [安装器](install.py)从 [poteto-mode](zstack/pstack/skills/poteto-mode/SKILL.md) 取选路说明、流程和 24 条原则的适用情境，从 24 个专项技能的原始描述生成用途索引，嵌入[主控入口](skills/zstack/SKILL.md)。模型按目标选择，正文按需打开。专项方法包括大型或未匹配任务使用的 [figure-it-out](zstack/pstack/skills/figure-it-out/SKILL.md)。
- **执行步骤。** [guide.py](skills/zstack/scripts/guide.py) 打开固定版本的上游正文。`--task refactoring` 同时登记验收、返回[重构步骤](zstack/pstack/skills/poteto-mode/playbooks/refactoring.md)和本机线索。恢复时直接读同一流程。询问原因时可只读打开 [investigation](zstack/pstack/skills/poteto-mode/playbooks/investigation.md)，无需建任务。
- **交接。** 原生子代理和 T3 任务书的 `--brief` 共用 [worker.md](zstack/pstack/skills/poteto-mode/worker.md) 的验收约定。主控提供当前授权与证据。[队列回执](skills/zstack/references/run.md)区分已验收、在办、缺项和冲突。
- **适配边界。** [Codex 适配](skills/zstack/scripts/pstack.py)保留 16 份通用流程，按上游原编号节选。开 PR、值守、合并、两种 Autopilot 和清理工作区这六份流程不接入。原件逐字保留，执行时移除指定模型、强制派发、默认提交等平台步骤。用户指令、Codex / T3 规则、[科研协议和 ARIS](skills/zstack/references/explore.md)决定权限、工具和验收。没有安装 Cursor 插件或新增顶层技能。

[六项行为验收](skills/zstack/references/improve.md#评估-zstack)关注主线是否推进、验证是否适度、交接是否减少重做、旧经验是否改变选择、汇报能否看懂、行动是否符合授权。

## 安装或升级

需要 Python 3.9 以上（含 3.9）、Git 和此私有仓库的读取权限。新电脑在独立工作目录运行下面的命令。用 SSH 时可换成 `git@github.com:Sisyphus27/zstack.git`。

**Windows PowerShell**

```powershell
git clone --depth 1 https://github.com/Sisyphus27/zstack.git
py -3 .\zstack\install.py
```

**macOS 或 Linux**

```sh
git clone --depth 1 https://github.com/Sisyphus27/zstack.git
python3 ./zstack/install.py
```

**已有安装**　在原仓库目录运行 `py -3 install.py --update`（Windows）或 `python3 install.py --update`（macOS / Linux）。它快进拉取并重新部署。V11 沿用本机任务、经验和 Hook 开关。旧任务首次收口时也要把已有依据对应到原验收，无需重做已通过的检查。新装没有个人案例，有旧报告时会沿用。V6 的经验同步在升级后停止，早期 Git 提交中已有的记录仍然保留。

沿用 `--zstack-v7` 作为已有 Hook 的安装标记。首次安装或命令变化后，在 Codex CLI 输入 `/hooks`，核对并信任命令指向本机 `workflow.py --zstack-v7` 的 ZStack 处理器。[Codex 要求用户确认信任](https://learn.chatgpt.com/docs/hooks)。安装器不代为批准。使用同一 Codex 环境的 T3 可以加载技能。旧会话可能沿用启动时的事件列表，变更注册后用新会话核实实际事件。技能可读、事件已注册和实际纠偏分别验证。

安装器打印生效路径。新安装默认使用 `~/.agents/skills/zstack`，原有 Codex 安装沿用 `~/.codex/skills/zstack`，设置了 `CODEX_HOME` 时使用其下的 `skills/zstack`。安装只合并[触发规则](trigger.md)和自有事件处理器，替换前的文件备份到本机数据目录的 `backups/`。运行 `python3 install.py --no-hooks` 可移除自有处理器并记住选择，用 `--hooks` 恢复。Windows 下把 `python3` 换成 `py -3`。

## 日常如何运行

- **多阶段任务**用真实产物定义完成条件。支线达标就回主线。接续时按 [session-pickup](zstack/pstack/skills/poteto-mode/playbooks/session-pickup.md) 核对未决项，按 [ketchup](zstack/pstack/skills/ketchup/SKILL.md) 先说问题、变化和影响。
- **历史与交接**使用原有 5 个 Hook。`UserPromptSubmit` 即使尚未建任务也可提示强匹配的本机经验。已有任务时结合本次提问和原目标、当前结果、最新纠正，最多提示一条。`SessionStart` 在恢复或压缩后提示状态。`SubagentStart` 和 `SubagentStop` 负责原生子代理交接。T3 委派由主控提供任务书。处理器不读取聊天历史，不保存提问或回传原文。
- **停止前纠偏**对照本轮登记的验收和未决项。即使漏填 `pending`，缺少原目标的依据时 `Stop` 也可按 [Codex 续行协议](https://learn.chatgpt.com/docs/hooks#stop) 提醒一次。新提问或恢复使旧提醒失效。计划模式、已续行、暂停或只剩在办项等待时放行。提醒不扩大授权。没有记录、关闭 Hook 或入口不支持时，仍由主控对照原任务判断。
- **查为什么这样做**时用 [recall](zstack/pstack/skills/recall/SKILL.md) 对照已有记录和现状。已登记的任务复用 [show-me-your-work 的表头](zstack/pstack/skills/show-me-your-work/references/decision-log-template.tsv)，由 Python 在本机数据目录 `decisions/` 下按项目追加关键决定、结果、纠正及逐项依据。仅更新当前动作不追加。结案后保留决策记录，检索返回相关行和文件位置。历史和效果记录都不能替代原始证据，也不会自动改写技能。
- **操作反复失败时**，主控直接看输出和退出码。升级会移除旧的 ZStack `PostToolUse`，保留其他工具注册的处理器。
- **有真实反馈时**，按[经验反馈](skills/zstack/references/learn.md)判断改变了哪项行动、产生了什么后果。仅阅读案例不记功。保留反例和适用条件，修改通用规则仍需相应授权。用 [reflect](zstack/pstack/skills/reflect/SKILL.md) 筛可复用经验，重复出错时按 [correct](zstack/pstack/skills/correct/SKILL.md) 找最早能消除错误的位置。Hook 提供线索，是否采纳由主控根据证据和授权判断。

案例可补充 `cues` 字段记录情境和旧称。工具只做本地词语匹配，主控根据实际问题判断是否适用，并按需核对项目记录。新经验默认适用于最近的项目目录，以绑定目录或 Git 根目录识别。两者都没有时按当前目录区分。需要固定名称时运行 `python3 install.py --project "Demo=/实际项目目录"`。明确可跨项目复用的经验可指定 `scope` 为 `*`，使用反馈仍按项目区分。请勿写入凭据、隐私或原始聊天。

## 手动查看

通常由主控从当前对话的启动目录调用安装后的 `scripts/guide.py`。恢复点按会话和启动项目隔离。实际目标另有仓库时，首次登记加 `--project 项目名或绝对目录`。后续调用和 Hook 沿用该目标。单独检索其他项目也用 `--project`，不会改绑当前任务。写入时从标准输入传入 UTF-8 JSON。例子中的路径替换成安装器打印的技能目录。

```sh
python3 /path/to/skills/zstack/scripts/guide.py --find "兼容 迁移"
python3 /path/to/skills/zstack/scripts/guide.py --project /path/to/project --find "导入迁移" recall
python3 /path/to/skills/zstack/scripts/guide.py --offline investigation explain-the-number
echo '{"goal":"迁移导入入口","boundary":"只改本地导入器","done":"同一输入产生相同条目"}' | python3 /path/to/skills/zstack/scripts/guide.py --offline --task refactoring
echo '{"proof":{"同一输入产生相同条目":"对照报告 diff.txt 显示条目一致"}}' | python3 /path/to/skills/zstack/scripts/guide.py --offline --task
python3 /path/to/skills/zstack/scripts/guide.py --finish "新入口输出等价"
```

| 参数 | 用途 |
|---|---|
| `--task 流程名`、`--brief` | 开始时传入 `goal`、`boundary`、`done`。后续用 `--task` 传变化，切换流程再带名字。无参数查询取回当前流程。支线用 `return_when`，可立即做的主线缺口用 `pending`，暂停及恢复条件用 `hold`。解除时相应字段传 `null`。可选 [work 回执](skills/zstack/references/run.md)会自动区分复用、冲突、缺项和在办。用 `--brief` 交接 |
| `done`、`proof` | `done` 是一句验收或多项列表。按原文逐项用 `proof` 记录实际结论与证据位置，撤回失效依据传 `null`。调整目标、边界或验收须用 `correction` 说明用户确认的变更 |
| `--finish "实际结果"`、`--cancel` | `--evidence` 可补充总依据。逐项依据不齐、支线未返回、仍有缺口、暂停或有未验收回执时保留任务。工具检查覆盖情况，主控核实证据是否真的支持结论。仅用户取消时使用 `--cancel` |
| `--find 关键词`、`--all` | 按情境检索或列出当前范围的全部活跃摘要。用编号取详情 |
| `--save`、`--save --based-on 版本号` | 本机新增、修订、合并或归档经验 |
| `--effect 版本号`、`--history 编号` | 记录实际影响，查看各版本及本项目的反馈 |

## 跟踪 pstack

[版本清单](zstack/pstack/source.json)固定上游提交、目录和每份原件的 Git 哈希。原件按 [MIT 许可](zstack/pstack/LICENSE) 分发，保留作者署名。

安装、新建任务和日常无参数查询会检查公开目录，日常检查缓存 24 小时。只请求上游公开版本和文件，案例和路径不随检查发送。可加 `--offline` 或设置 `ZSTACK_OFFLINE=1`。断网时继续使用已安装的原件。

1. `python3 install.py --check` 只读比较上游，列出变更、文档引用及当前范围内相关案例的编号。可加 `--include skills/<名称>/SKILL.md` 或 `--include skills/poteto-mode/playbooks/<名称>.md` 评估新增方法。
2. 核对差异和适用性后运行 `python3 install.py --accept <完整提交号>`，保留已确认的 `--include` 参数。只更新选定的原件和清单。已选文件被移除时保留原版本。
3. 核对 `git diff` 和适配后保留的指令，再运行 `python3 install.py`。安装前会校验原件和节选位置。若上游改写了相关段落，先核对并调整 [pstack.py](skills/zstack/scripts/pstack.py) 中的定位，再部署。用 `python3 -B -m unittest discover -s tests` 验证安装、恢复和边界。确认发布后提交和推送。其他电脑用 `--update` 跟进。
