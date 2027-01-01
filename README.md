# zstack · 日常科研入口

日常科研直接向当前主控提问，无需点名技能、建立 Git 仓库或登记项目。ZStack 提供方法索引和原件位置。主控围绕用户目标按需选用 PStack 和 ARIS，自行决定是否组合、先用哪个。已有项目沿用自己的技能选择。普通资料目录也可取用本机 ARIS 的四项通用能力。

例如问「这些数据能证明政策有效吗」，原表与评审意见的差异可能来自统计口径，也可能来自比较组选择。主控依据原始材料作判断。具体领域的例子留在文档和验收材料里，日常入口不规定核查清单或答复格式。问因和讨论默认只读。完整审计、实验和成稿需明确要求并满足原生流程的条件。

## 日常安装

只需 Python 3.9 以上版本、`install.py` 和同目录下的 `vendor/pstack/`。安装和预览都可离线运行。先用 `--home` 指定独立目录试装。去掉该参数才会使用当前用户目录。

```sh
python -I -S -B install.py --home ../trial-home --dry-run
python -I -S -B install.py --home ../trial-home
python -I -S -B install.py --home ../trial-home --dry-run
```

第三条应显示零个待写文件。只需要 PStack 原件时加 `--pstack-only`，它只处理 `~/.pstack/`。默认安装另向两端添加手动快捷入口，分别写入一段常驻规则和同一份按需读取的科研指引。

| 客户端 | 常驻规则 | 科研指引 |
| --- | --- | --- |
| Codex | `~/.codex/AGENTS.md` | `~/.codex/docs/zstack-research.md` |
| Antigravity | `~/.gemini/GEMINI.md` | `~/.gemini/docs/zstack-research.md` |

规则和指引由 [独立安装器](install.py) 生成。指引链接到已校验的 PStack 原件，记录本机独立安装器的绝对路径。请把 `install.py` 放在可信的固定位置，保留它供按需定位 ARIS。定位不依赖本仓库其余文件。更换安装器目录时，先备份并移出两端的原版指引，在新位置重新预览和安装。安装器不会静默改写已有指引里的程序路径。日常安装不装项目管理模板、回调或运行时，也不遍历 T3 提供方目录。

已有前四版日常入口可重复运行默认安装。安装器只更新可识别的受管段和原版指引，保留个人文字、同名外部技能和已有的 Gemini 规则硬链接。遇到未知指引或定制受管段时，两端都暂停写入。升级后新开会话，按[行为验收](tests/behavior.md#默认入口)核对实际使用。

正式流程的分工和数据权限以项目启用的原生技能为准。例如 `experiment-audit` 把实验内容的读取和判断交给独立审查员，主控只整理文件路径。可用[日常科研盲测](tests/behavior.md#日常科研盲测)核对回答和实际打开的文件。

**从旧版切换**。默认安装遇到旧版受管段会在写入前停止。确需切换该用户的两个客户端时，先用 `--daily --dry-run` 核对范围，备份后再用 `--daily`。仅切换可识别的全局入口及快捷方式，已安装的旧组件、项目包、项目规则和任务保持原状。已绑定项目仍按自身规则运行，切换不代表停止其后台。自定义受管内容或改动过的原件会阻止写入。

日常入口和旧版受管升级不能同时维护同一份全局规则。仍依赖旧版自动更新的账户应保留旧配置。切换后，旧版同步和安装会拒绝覆盖日常入口。未登记自动更新的用户可重复运行默认安装。

**多机更新**　推送 `main` 后，由发布机签名发布到 `deploy/daily`。按[统一分发](docs/daily-channel.md)登记的设备自动验签更新。旧项目保留独立的 [`deploy/stable` 通道](docs/releases.md)。解释器、ARIS 仓库位置、启用选择和宿主共享链接留在各机。

## 普通目录使用 ARIS

沿用官方安装器保存在 `~/.aris/repo` 的单行本机仓库绝对路径。ZStack 不修改这份记录，不复制 ARIS，不注册第二组同名技能。常驻规则引导主控按需读科研指引。指引提供只读定位命令，主控在当前资料目录运行，用户可直接提问。

| 原生方法 | 用途 | 配套工具 |
| --- | --- | --- |
| `analyze-results` | 结果对齐、波动和异常解释 | 直接读原文 |
| `openalex` | 跨学科检索 | `openalex_fetch.py`，解释器需有 `requests` |
| `semantic-scholar` | 引文和发表信息 | `semantic_scholar_fetch.py` |
| `arxiv` | 预印本检索 | `arxiv_fetch.py` |

例如从普通目录用实际的安装器路径核查一项。Windows 可将 `python` 换成 `py -3`。需要解析 Codex 的 TOML 配置时请用 Python 3.11 以上版本安装。macOS 和 Linux 的指引会记录安装时使用的解释器绝对路径，复装时沿用同一个解释器。若需更换路径，按上文更换安装器目录的方式备份并重新生成指引。

```sh
python -I -S -B "/path/to/install.py" --locate-aris openalex --client codex
```

成功返回 JSON。主控读 `skill`，检索时另核对 `contract`，用受信任的 Python 加 `-I -B -X utf8` 和 `helper` 绝对路径执行原生查询，先检查 `search --help`。在此模式下，OpenAlex 需要解释器自身或虚拟环境内的 `requests`。定位不执行上游程序，不联网，不更改项目。定位成功并不证明本机已有所有依赖、服务在线或正文可读。普通讨论不自动下载、写 Wiki 或调用审稿员。

已有项目优先使用宿主明确启用的入口。`--client codex` 或 `--client gemini` 仅区分当前宿主的个人技能目录，省略时核对两端。定位器遇到项目安装清单、同名入口、该项拒选或禁用记录就停止全局取用。任一端按名称禁用的方法，两端的全局定位都会停用，另一端的原生配置保持原样。定位器只核对本机可见的配置，宿主临时限制、用户授权和项目规则仍由主控遵守。不得切换宿主绕过。正式审计、实验和成稿按原生流程另行授权。

定位器只接受 [已核对的上游原件](install.py)（ARIS `a8fa389f`）。若上游更新，仅涉及变更文件的定位受影响。复核对应技能、工具和共享约定后再更新 `ARIS_BLOBS`。缺少可信原件时，保留 PStack 与其他可用方法，说明缺口。不要从当前目录的同名脚本或 `ARIS_REPO` 环境变量补位。

## 旧版项目管理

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

### 旧版离线演练

在仓库根目录运行以下命令。需要 Python 3.9 或更高版本，仅使用标准库。文中的 `python` 在 macOS 上可换成 `python3`，在 Windows 上可换成 `py -3`。

```sh
python -B -m examples.rehearse
python -B -m unittest discover -s tests -v
```

[离线演练](docs/acceptance.md)用文档检索示例演示交接。执行者报告首条检索结果没有变化，依赖这项改善的操作暂停。切换主控后，独立的导出任务仍可完成。演练使用临时目录和模拟的 T3 记录，实际运行 MCP 子进程、SQLite 事务及导出函数。

### 旧版入口

| 用途 | 操作 | 影响范围 |
| --- | --- | --- |
| 换主控后继续讨论 | [绑定项目并读取讨论记录](docs/project.md) | 目标目录内的规则和项目包 |
| 给任务设置前置条件 | [接入运行时](docs/runtime.md) | 指定状态库、宿主和执行器 |
| 演练主控交班和领单 | [建立专用工作区](docs/station.md) | 新的空目录和绑定的任期 |
| 手动调用 pstack 剧本 | [使用 z-mode](skills/z-mode/SKILL.md) | 当前用户的客户端配置 |

## 旧版安装和换机

每台主机用实际运行客户端的系统用户执行安装。先核对仓库来源、提交号和工作区改动，再决定需要安装哪些组件。拉取代码不会自动改动已安装的入口、运行时或已绑定项目。

已部署日常监控的设备支持[一次签名发布与多机更新](docs/releases.md)。登记后使用 `python3 -I -S -B examples/fleet.py publish` 发布已经审核并推送的 main。未登记的设备仍使用以下手动流程。

### 一次同步已有安装

旧版完整试装先在同一隔离目录执行 `--legacy --no-provider-repair`，再运行 `--sync`。`--sync` 保留常驻规则、映射、覆写、ARIS 适配文件和快捷方式。两者均不会升级已绑定的项目包。先在测试项目核对 `doctor`、两端规则和主控实际输出。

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

### 旧版双端技能

旧版全套接续入口需要完整源码。加 `--no-provider-repair` 跳过提供方扫描和修复。仅在确实要维护旧版提供方链接时省略它。

```sh
python -B install.py --legacy --no-provider-repair --dry-run
python -B install.py --legacy --no-provider-repair
```

先查看预览并备份受影响文件。旧版安装器校验上游清单和原件，将原件安装到 `~/.pstack/`，按本机路径生成客户端文件。独立运行时另行安装。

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

1. 运行 `python -B install.py --check`，查看已选原件、清单外变动和路由缺口。科研适配可用 `--check-research` 同查 ARIS 上游目录与已核基线的差异，不安装或执行上游技能。上游检查和同步需要访问 GitHub。两者都只在维护时运行。
2. 用 `python -B install.py --accept <40位提交号> --dry-run` 预览。复核新增工具、权限和委派规则。去掉 `--dry-run` 只更新仓库内的上游原件。
3. 按[行为验收](tests/behavior.md)核对现有入口、宿主限制、反例和增量收益。重跑离线演练、[旧版迁移和回退](docs/releases.md)，在独立目录试装后再部署。pstack 整棵目录未变时保留原清单。
4. 回滚时从已核准的上一版本重新试装，按备份恢复受影响的配置，保留用户修改。撤回项目绑定见[项目接续](docs/project.md#撤回项目绑定)。
