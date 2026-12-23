# 宿主映射

| Cursor | T3 |
| --- | --- |
| `todolist`/`AskQuestion` | 待办/必要提问 |
| `Task`/`poteto-agent` | Antigravity `delegate_task` 派 Codex，点名才原生。Codex 获准 `spawn_agent` 只读单层 ≤4 |
| `cloud` / `worktree` | 本机 `shared` 分区或串行，禁 `worktree` |
| `control-ui`/`control-cli`/`typescript-best-practices` | 实跑 `.agents/skills/verify-*/SKILL.md` 报失配 |
| `create-skill` | `.agents/skills/`，验收须点名获准 |
| `deslop` | 删冗表/重复哈希 |
| `Opening a PR` | [本机交付](#local-finish) |
| 跳过剧本 | `babysit`、`shipping`、`autonomous-run`、`autopilot-full`、`autopilot-stack`、`worktree-cleanup` |
| PR 流水线 / Bugbot / `/loop` | 跳过 |

- `pstack-models.mdc` 点名优先。全仓/长轨迹/编码/原型/实跑/核验/部署 `gpt-6.2-sol` high/xhigh。只读建模/反证/架构/arena/interrogate/冷审/persistent/音频或 Sol 同验收两败 `gpt-6.3-astra` xhigh/max。图像/图表/visual-parity `gpt-6.1-terra`，提取/清洗字段 `gpt-6-luna`。
- `serviceTier: "default"`，本单点名 `fast`/`ultrafast` 才用 `"priority"`/`"ultrafast"`。不支持/`at capacity` 直报，禁换模降档。`persistent` 本单确认，单假设，两轮无进展停。
- 本机限时/量须本单明示。主控禁实验长脚本。
- `pause-safely` 只留断点，禁擅自提交 `wip:`。`how`/`why`/`blast-radius`/`architect` 守 T3 权限/科研禁竞稿，核项目实录，勿限 PR/Git。

## Delegation

```text
Read <PSTACK_DIR>/skills/poteto-mode/worker.md before anything else.
编码/重构/剧本另读 <PSTACK_DIR>/skills/poteto-mode/SKILL.md（取舍读 principle-*，盲审省本行/修法）。
T3 覆写：禁提问、开 PR、写正文。守本单读写/数据边界，禁读 z-mode 与未交办技能。写单禁转派，受阻附证据交回。
科研主仓单主干，禁 `worktree`、并行分支与多实现竞稿。
照传获准 Goal/原件/停线。附本单作用/上下游须保前提/已有共享记录最小指针。构想待验，调研可报缺证。单项可验，独立同类可并，禁预定结论/配方/后续。
完工也须主动回传前提失效/口径变更/上下游冲突的全局影响，主控统筹。自检默认只报异常。
```

派后报链接/模型/档位/权限。审研限诊断/可证伪假说，原型禁抄求解器。

## Local finish

核脏树/边界/回执/主指标/反例。接续先核共享记录与原件，同入口/输入/实现/判据即复用，仅补缺或重查失效。明细含命令/退出码，落盘附链接。仅判断/关键证据/前提/续点变化才由主控合并入共享记录。压缩提醒另开会话。
