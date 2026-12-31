# zstack · 跨会话任务管理

源码候选版 `0.11.4`。zstack 让多个主控接续同一项目，保留目标、待决问题、任务依赖和核验结果。日常讨论可以使用项目入口，涉及外部操作时由宿主程序核对授权与证据。

用 `python -I -S -B examples/t3_projects.py list --home <本机T3数据目录>` 清点未归档的 T3 项目。经授权可以[监听新增目录](docs/research-workflow.md#发现和登记新增项目)，分别登记、核验回调和查看每条对话的运行。Codex 可在当前对话直接分工，也可与 Gemini 前台共用本机 Codex 后台研究工作流。升级不会启动监听、添加信任或更改已有登记。

在 T3 的 Codex 提供原生多代理工具时，[项目入口](docs/project.md#研究分工)会提示主控在形成判断前找出能改变取舍的争点。用户已明确允许该范围协作且授权仍有效时，主控按[任务需要](skills/z-mode/harness-t3.md)安排只读核查，自己检查另一条依据。改题时重新判断，单查直接回答。实际派发由主控发起。回调不启动助手，也不授予权限。

获准[默认持续研究](docs/research-workflow.md)的项目，在新旧普通对话里都可以直接提研究问题。Codex 主控沿用当前对话，获准时把能改变选择的依据交给同机只读助手核查。明确要求另开后台或已有工作流时走原入口。Gemini 保留原登记方式。缺少上文时可补充后接续。先判断再修改的任务，只能转交可独立核查的原文片段。每个对话独立接续，退出后本对话转回手动。已有手动登记和未登记项目不会因升级自动开启。研究回报供判断，正式验收仍按[原有工单](docs/runtime.md#接收反馈)办理。

[观测到结束](docs/feedback.md#数据边界)只表示该次工作已结束，结果仍待核验。主控已登记科研自检时，[结束检查](docs/feedback.md#科研交付与结束检查)可以提醒本轮新增的原生回传。现有项目需一并更新项目包和受管指引。单独 `--sync` 不升级项目内的规则或程序。

核对某轮是否有原生助手参与时，先核实 `doctor` 的 `monitor.as_of` 与 `monitor.observed_run.run`，再查看该轮的 `confirmed_native`。`resume` 分开显示最近观测轮和含历史的直属窗口。归属不明或覆盖不全时保留未知，详见[观测范围](docs/feedback.md#数据边界)。

0.10.9 接续 10.8.1，调整了版本编号。迁移按已知程序包摘要及签名发布历史判断。现有 `.zstack/v10.pyz` 路径、绑定、账本和回调命令继续使用。见[升级与回退](docs/releases.md)。

开放研究按需读[科研方法](skills/z-mode/references/research.md)。换主控时，先核对[用户确认的阶段问题](docs/project.md#接续已确认的阶段)与最新原话。遇到影响选择的分歧，说明哪种观察会改变建议。T3 上绑定的 Codex 主控可以从原话重新列出交付，核对答复是否保留关键前提。可选的[结束检查](docs/feedback.md#科研交付与结束检查)对可确认的缺口同轮合计提醒一次。自检不证明结论正确，也不签发权限。单装技能不会自动续答。

主控答复默认只提供用户需要的内容。允许留存时，讨论候选经本地标准输入写入，正式决策、否决前提、待核任务和执行回执在同一项目账本中分开记录。旧讨论可只读回放。详见[接续与写入边界](docs/project.md#如何接续讨论)。

启用 [T3 观测与反馈](docs/feedback.md) 后，换主控时运行一次 `python -B .zstack/v10.pyz resume`，先看 `working` 中的用户修正线索、在途委派和需要回到主问题核对的证据。查看委派明细可用 `resume --full`。默认安装不启用后台进程或提供方回调。

## 快速体验

在仓库根目录运行以下命令。需要 Python 3.9 或更高版本，仅使用标准库。文中的 `python` 在 macOS 上可换成 `python3`，在 Windows 上可换成 `py -3`。

```sh
python -B -m examples.rehearse
python -B -m unittest discover -s tests -v
```

[离线演练](docs/acceptance.md)用文档检索示例演示交接。执行者报告首条检索结果没有变化，依赖这项改善的操作暂停。切换主控后，独立的导出任务仍可完成。演练使用临时目录和模拟的 T3 记录，实际运行 MCP 子进程、SQLite 事务及导出函数。

## 选择入口

| 用途 | 操作 | 影响范围 |
| --- | --- | --- |
| 换主控后继续讨论 | [绑定项目并读取讨论记录](docs/project.md) | 目标目录内的规则和项目包 |
| 给任务设置前置条件 | [接入运行时](docs/runtime.md) | 指定状态库、宿主和执行器 |
| 演练主控交班和领单 | [建立专用工作区](docs/station.md) | 新的空目录和绑定的任期 |
| 手动调用 pstack 剧本 | [使用 z-mode](skills/z-mode/SKILL.md) | 当前用户的客户端配置 |

## 安装和换机

每台主机用实际运行客户端的系统用户执行安装。先核对仓库来源、提交号和工作区改动，再决定需要安装哪些组件。拉取代码不会自动改动已安装的入口、运行时或已绑定项目。

已部署日常监控的设备支持[一次签名发布与多机更新](docs/releases.md)。登记后使用 `python3 -I -S -B examples/fleet.py publish` 发布已经审核并推送的 main。未登记的设备仍使用以下手动流程。

### 一次同步已有安装

完整试装先在同一隔离目录执行默认安装，再运行 `--sync`。仅运行后者会保留旧常驻规则、映射、覆写和快捷方式。两者均不会升级已绑定的项目包。先在测试项目核对 `doctor`、两端规则和主控实际输出。

以下命令只用于同步独立运行时和已有标准入口。macOS 使用以下命令。

```sh
python3 -B install.py --sync --dry-run
python3 -B install.py --sync
```

Windows 使用以下命令。

```powershell
py -3 -B install.py --sync --dry-run
py -3 -B install.py --sync
```

同步只更新独立运行时、已知标准入口与科研指引。已更新的入口无需重复替换。入口缺失时先核对客户端目录及首次安装情况。自定义入口需人工核对差异。同步不覆盖项目已嵌入的运行时，不复制登录凭据和讨论记录。

从 0.10.12 升级[研究分工](docs/project.md#研究分工)还涉及宿主委派模板和项目 `AGENTS.md`。`--sync` 不更新这两处。已有标准安装按[受管更新](docs/releases.md)一并核对。项目受管段外的用户约定会保留，升级不会授予探索或委派权限。

成功后最后一行 JSON 提供 `version`、`launchers`、`switched`、`modules` 和 `sha256`。跨机核对时比较 Git 提交号及 `sha256`。该摘要覆盖运行时模块和启动器模板，排除用户目录差异。再次同步相同版本时 `switched` 应为 0。新开会话检查提供方是否实际加载项目入口。

### 仅更新已有的标准入口

```sh
python -B -m examples.switch --dry-run
python -B -m examples.switch
python -B -m examples.switch --dry-run
```

第一条列出可切换的文件。只在路径符合预期时运行第二条，然后复查。程序只更新可识别的标准 z-mode 入口与科研指引，含 10.8.0 和 10.8.1。遇到自定义版本会中止。空列表也可能表示入口尚未安装，需核对实际文件。更新后新开会话。已绑定的可信项目接续时运行一次 `resume`。复杂请求和点名剧本均按映射与覆写处理。单查直答，讨论只读。

### 安装独立运行时

```sh
python -B install.py --runtime --dry-run
python -B install.py --runtime
```

只安装到当前用户的 `~/.zstack/runtime/`。它不会覆盖项目已嵌入的 `.zstack/v10.pyz`，也不修改客户端入口或登录凭据。进入该运行时目录后运行 `python -B -m zstack --help` 检查模块能否启动。独立项目包自带运行时，可单独部署。

### 全新安装双端技能

需要部署 pstack、客户端规则和手动快捷入口时使用以下命令。此操作范围比入口切换更广。可加 `--home` 指定单独的试装目录。

```sh
python -B install.py --dry-run
python -B install.py
```

先查看预览并备份受影响文件。安装器校验上游清单和原件，将原件安装到 `~/.pstack/`，按本机路径生成客户端文件。默认安装不包含独立运行时。

| 客户端 | 技能 | 常驻规则 |
| --- | --- | --- |
| Codex | `~/.codex/skills/z-mode/` | `~/.codex/AGENTS.md` |
| Antigravity | `~/.gemini/config/skills/z-mode/` | `~/.gemini/GEMINI.md` |

[宿主映射](skills/z-mode/harness-t3.md)和[共享覆写](skills/z-mode/overlay.md)描述手动剧本的运行方式。选用 ARIS 时参阅[交接与回执检查](skills/z-mode/aris.md)。客户端验收见[行为检查](tests/behavior.md)。

## 控制边界和数据保护

- 发布仓库只分发通用代码和示例。项目包包含计划与证据，应留在授权范围内。不要把登录凭据、会话数据库、私有快照或生成的项目包提交到仓库。
- 多个设备需要接续同一段讨论时，使用同一 T3 环境和同一工作区。不同主机的本地状态互相独立。
- 已绑定的监视器在本地保存主控公开答复摘录。项目包接续时可从绑定线程临时读取用户引述，均须核对原件。正式核验、签发和执行由可信宿主管理。执行器仅约束已接入的操作，无法拦截任意 shell 命令。
- 客户端、提供方和项目规则决定主控能否实际调用入口。部署后应分别验证每个提供方。

## 更新上游与回滚

[上游清单](vendor/pstack/source.json)固定 [pstack](https://github.com/cursor/plugins/tree/main/pstack) 的版本和文件，保留 [MIT 许可](vendor/pstack/LICENSE)。

1. 运行 `python -B install.py --check`，查看已选原件、清单外变动和路由缺口。科研适配可用 `--check-research` 同查 RStack 参考目录，仅列差异，不下载执行 RStack 代码。上游检查和同步需要访问 GitHub。两者都只在维护时运行。
2. 用 `python -B install.py --accept <40位提交号> --dry-run` 预览。复核新增工具、权限和委派规则。去掉 `--dry-run` 只更新仓库内的上游原件。
3. 按[行为验收](tests/behavior.md)核对现有入口、宿主限制、反例和增量收益。重跑离线演练、[旧版迁移和回退](docs/releases.md)，在独立目录试装后再部署。pstack 整棵目录未变时保留原清单。
4. 回滚时从已核准的上一版本重新试装，按备份恢复受影响的配置，保留用户修改。撤回项目绑定见[项目接续](docs/project.md#撤回项目绑定)。
