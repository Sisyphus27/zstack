# 宿主映射

| Cursor | T3 |
| --- | --- |
| `todolist` / `AskQuestion` | 计划/对话，仅主控提问 |
| `Task` / `poteto-agent` | Antigravity 用 `delegate_task` 派 Codex，点名才原生。Codex 禁转派写单，只读经任务书授权可 `spawn_agent` 一层最多 4 路 |
| `cloud` / worktree | 本机分区/串行/隔离 |
| `control-ui` / `control-cli` / `typescript-best-practices` | 项目 `.agents/skills/verify-*/SKILL.md`。迁入口/参数/格式须实跑报失配 |
| `create-skill` | `.agents/skills/`，点名获准才改验收 |
| `deslop` | 另删未要求的总表、重复哈希 |
| `Opening a PR` | [本机交付](#local-finish) |
| 跳过剧本 | `babysit`、`shipping`、`autonomous-run`、`autopilot-full`、`autopilot-stack`、`worktree-cleanup` |
| PR 流水线 / Bugbot / `/loop` | 跳过 |

- `pstack-models.mdc` 点名优先。全仓/长轨迹，`feature`、`refactoring`、`bug-fix`、`perf-issue`、`hillclimb`、`prototype` 脚本/实测、批跑/核验/部署用 `gpt-6.2-sol`（`high`/`xhigh`）。
- 只读建模/反证、架构取舍、`arena`/`interrogate`、冷审、`persistent`、音频或 Sol 两次未过同一验收用 `gpt-6.3-astra`（`xhigh`/`max`）。难度不换模。图像/图表、 `visual-parity` 用 `gpt-6.1-terra`，字段提取/清洗用 `gpt-6-luna`。
- 每单传 `serviceTier: "default"`，本单点名 `fast`/`ultrafast` 才用 `"priority"`/`"ultrafast"`。不支持即报，禁换模降档。`persistent` 须确认，单假设，2 轮无进展停，`at capacity` 即报。
- 主控管待办/阶段。一单一项能改判，同类独立可并/合。先定早停/否决线，派后报链接、模型、档位及权限。

## Delegation

```text
Read <PSTACK_DIR>/skills/poteto-mode/worker.md before anything else.
编码/重构/剧本另读 <PSTACK_DIR>/skills/poteto-mode/SKILL.md（取舍读 principle-*；盲审省本行及修法预判）。
T3 覆写 PR/停机行：禁提问、开 PR 或写正文；守读写/数据范围，写单禁转派；受阻/否决带证据交回。
Goal、唯一可验任务、原件（Prototype 单一改判分叉及早停线）。
```

## Local finish

交付或判能否交付时实跑受影响 `verify-*`/已有验收。入口/输入/实现/判据相同、原件可核才复用。交成果链接、命令/退出码、证据及未验项。大阶段落盘/压缩提醒另开会话。
