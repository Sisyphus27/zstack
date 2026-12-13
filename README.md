# ZStack V7

给 Codex 用的科研与工程工作流。仓库分发[技能](skills/zstack/SKILL.md)、工具和选定的 [pstack 方法](https://github.com/cursor/plugins/tree/main/pstack)。**任务、经验和使用反馈都留在本机。** 日常使用直接说需求即可。简单问题直接处理，复杂任务由主控按当前决定选方法。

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

**已有 V6 的每台电脑请先升级。** 在原仓库目录运行 `py -3 install.py --update`（Windows）或 `python3 install.py --update`（macOS / Linux）。它快进拉取当前跟踪分支并重新部署。V6 客户端在更新前仍可能发送待发记录。V7 只在本机读取已有案例、旧版待发目录和本机修订，保留原来的适用范围。V7 已从当前版本移除案例，既往 Git 提交仍保留历史。新装默认从空库开始，已有本机旧报告时会沿用。

安装后在 Codex CLI 输入 `/hooks`，核对并信任命令指向本机 `workflow.py --zstack-v7` 的 ZStack 处理器。[Codex 要求用户确认信任](https://learn.chatgpt.com/docs/hooks)。安装器不代为批准。随后打开新会话。使用同一 Codex 环境的 T3 可以加载技能，事件是否触发取决于该入口。要确认加载，可问 `$zstack 只读查看本机索引和 refactoring 原文`。

安装器打印生效路径。新安装默认使用 `~/.agents/skills/zstack`，原有 Codex 安装沿用 `~/.codex/skills/zstack`，设置了 `CODEX_HOME` 时使用其下的 `skills/zstack`。安装只合并[触发规则](trigger.md)和自有事件处理器，替换前的文件备份到本机数据目录的 `backups/`。运行 `python3 install.py --no-hooks` 可移除自有处理器并记住选择，用 `--hooks` 恢复。Windows 下把 `python3` 换成 `py -3`。

## 日常如何运行

- **有多阶段任务时**，主控记录原问题、边界和验收。在转向、分工、接续和交付时回看。使用已有计划和证据，支线结束就回到主任务。
- **事件提醒**仅使用 5 个 Hook。已有任务记录时，`SessionStart` 和 `UserPromptSubmit` 在恢复、压缩或继续提问时提示目标，`SubagentStart` 和 `SubagentStop` 负责原生子代理的交接与经验候选，`Stop` 保留未决信号。处理器不读取会话历史，不保存回传原文，不追加模型轮次。T3 委派由主控提供任务书。
- **操作反复失败时**，主控直接看输出和退出码。升级会移除旧的 ZStack `PostToolUse`，保留其他工具注册的处理器。
- **有真实反馈时**，按[经验反馈](skills/zstack/references/learn.md)判断改变了哪项行动、产生了什么后果。仅阅读案例不记功。保留反例和适用条件，修改通用规则仍需相应授权。思路参考 [reflect](https://github.com/cursor/plugins/blob/main/pstack/skills/reflect/SKILL.md) 和 [show-me-your-work](https://github.com/cursor/plugins/blob/main/pstack/skills/show-me-your-work/SKILL.md)。

新经验默认适用于最近的项目目录，以绑定目录或 Git 根目录识别。两者都没有时按当前目录区分。需要固定名称时运行 `python3 install.py --project "Demo=/实际项目目录"`。明确可跨项目复用的经验可指定 `scope` 为 `*`，使用反馈仍按项目区分。请勿写入凭据、隐私或原始聊天。

## 手动查看

通常由主控调用安装后的 `scripts/guide.py`。在目标项目运行，写入时从标准输入传入 UTF-8 JSON。例子中的路径替换成安装器打印的技能目录。

```sh
python3 /path/to/skills/zstack/scripts/guide.py --find "兼容 迁移"
python3 /path/to/skills/zstack/scripts/guide.py refactoring
```

| 参数 | 用途 |
|---|---|
| `--task`、`--brief`、`--finish` | 记录或更新目标、读取交接摘要、完成后移除当前任务。字段见[技能](skills/zstack/SKILL.md) |
| `--find 关键词`、`--all` | 按情境检索或列出当前范围的全部活跃摘要。用编号取详情 |
| `--save`、`--save --based-on 版本号` | 本机新增、修订、合并或归档经验 |
| `--effect 版本号`、`--history 编号` | 记录实际影响，查看各版本及本项目的反馈 |

## 跟踪 pstack

[版本清单](zstack/pstack/source.json)固定上游提交、目录和每份原件的 Git 哈希。当前包含 28 份方法和 [MIT 许可](zstack/pstack/LICENSE)。上游原文仅供参考。

安装和日常无参数查询会检查公开目录，日常检查缓存 24 小时。只请求上游公开版本和文件，案例和路径不随检查发送。可加 `--offline` 或设置 `ZSTACK_OFFLINE=1`。断网时继续使用已安装的原件。

1. `python3 install.py --check` 只读比较上游，列出变更、文档引用及当前范围内相关案例的编号。可加 `--include skills/<名称>/SKILL.md` 或 `--include skills/poteto-mode/playbooks/<名称>.md` 评估新增方法。
2. 核对差异和适用性后运行 `python3 install.py --accept <完整提交号>`，保留已确认的 `--include` 参数。只更新选定的原件和清单。已选文件被移除时保留原版本。
3. 核对 `git diff`，运行 `python3 install.py` 部署并验证。确认发布后提交和推送。其他电脑用 `--update` 跟进。
