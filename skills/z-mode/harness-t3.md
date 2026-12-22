# 宿主映射

| Cursor | T3 |
| --- | --- |
| `todolist` / `AskQuestion` | 列待办，问必要授权/难测取舍 |
| `Task` / `poteto-agent` | Antigravity `delegate_task` 派 Codex，点名才原生。Codex 获准只读 `spawn_agent`，一层最多 4 路 |
| `cloud` / `worktree` | 本机 `shared` 分区或串行，禁 `worktree` |
| `control-ui` / `control-cli` / `typescript-best-practices` | `.agents/skills/verify-*/SKILL.md`，实跑报入口/参数/格式失配 |
| `create-skill` | `.agents/skills/`，点名获准才改验收 |
| `deslop` | 删多余总表/重复哈希 |
| `Opening a PR` | [本机交付](#local-finish) |
| 跳过剧本 | `babysit`、`shipping`、`autonomous-run`、`autopilot-full`、`autopilot-stack`、`worktree-cleanup` |
| PR 流水线 / Bugbot / `/loop` | 跳过 |

- `pstack-models.mdc` 点名优先。全仓/长轨迹/编码/原型/实测/批跑/核验/部署用 `gpt-6.2-sol`（`high`/`xhigh`）。
- 只读建模/反证/架构/`arena`/`interrogate`/冷审/`persistent`/音频或 Sol 同验收两败用 `gpt-6.3-astra`（`xhigh`/`max`）。难度不换模。图像/图表/`visual-parity` 用 `gpt-6.1-terra`，字段提取/清洗用 `gpt-6-luna`。
- `serviceTier: "default"`，本单点名 `fast`/`ultrafast` 才用 `"priority"`/`"ultrafast"`。报不支持/`at capacity`，禁换模降档。`persistent` 本单确认，单假设，2 轮无进展停。
- 本机限时/量须用户本单明示。主控禁长脚本跑实验。

## Delegation

```text
Read <PSTACK_DIR>/skills/poteto-mode/worker.md before anything else.
编码/重构/剧本另读 <PSTACK_DIR>/skills/poteto-mode/SKILL.md（取舍读 principle-*，盲审省本行/修法）。
T3 覆写：禁提问、开 PR、写正文。守本单读写/数据边界，禁读 z-mode 与未交办技能。写单禁转派，受阻附证据交回。
科研主仓单主干，禁 `worktree`、并行分支与多实现竞稿。
原样传获准 Goal/原件/停线。疑问/猜想待验。唯一可验项（独立同类可并）。禁实现配方/后续步骤/未交办触发符。自检默认只报异常。
```

动工前明示换哪步。审阅/调研只交诊断/可证伪假说。原型禁抄求解器，过线再正式对照。派后报链接/模型/档位/权限。

## Local finish

主控核边界（含脏树）/退出码/回执/主指标/反例。同入口/输入/实现/判据且原件可核即复用，补缺/失配。指标全表/版本明细/命令/退出码落盘，聊天给报告/原件链接。落盘/压缩提醒另开会话。
