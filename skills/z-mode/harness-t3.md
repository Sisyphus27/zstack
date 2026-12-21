# 宿主映射

| Cursor | T3 |
| --- | --- |
| `todolist` / `AskQuestion` | 主控列待办，白话问必要授权或查测难定的取舍 |
| `Task` / `poteto-agent` | Antigravity 用 `delegate_task` 派 Codex，点名才原生。Codex 写单禁转派，只读获准可 `spawn_agent` 一层最多 4 路 |
| `cloud` / `worktree` | 本机 `shared` 分区或串行，禁 `worktree` |
| `control-ui` / `control-cli` / `typescript-best-practices` | `.agents/skills/verify-*/SKILL.md`。迁入口/参数/格式实跑报失配 |
| `create-skill` | `.agents/skills/`，点名获准才改验收 |
| `deslop` | 删未要求的总表、重复哈希 |
| `Opening a PR` | [本机交付](#local-finish) |
| 跳过剧本 | `babysit`、`shipping`、`autonomous-run`、`autopilot-full`、`autopilot-stack`、`worktree-cleanup` |
| PR 流水线 / Bugbot / `/loop` | 跳过 |

- `pstack-models.mdc` 点名优先。全仓/长轨迹、编码、原型/实测、批跑/核验/部署用 `gpt-6.2-sol`（`high`/`xhigh`）。
- 只读建模/反证、架构、`arena`/`interrogate`、冷审、`persistent`、音频或 Sol 同验收两败用 `gpt-6.3-astra`（`xhigh`/`max`）。难度不换模。图像/图表和 `visual-parity` 用 `gpt-6.1-terra`，字段提取/清洗用 `gpt-6-luna`。
- `serviceTier: "default"`，本单点名 `fast`/`ultrafast` 才用 `"priority"`/`"ultrafast"`。不支持即报，禁换模降档。`persistent` 须本单确认，单假设，2 轮无进展停，`at capacity` 即报。
- 双端本机算力只按用户本单要求限时或限量。主控禁写长脚本自跑实验。快测过线再扩全量。
- 一单一改判项，独立同类可并。任务书只给目标/读写边界/原件/停线，禁实现细节、后续步骤及非本单技能触发符。派后报链接/模型/档位/权限。

## Delegation

```text
Read <PSTACK_DIR>/skills/poteto-mode/worker.md before anything else.
编码/重构/剧本另读 <PSTACK_DIR>/skills/poteto-mode/SKILL.md（取舍读 principle-*，盲审省本行及修法）。
T3 覆写：禁提问、开 PR、写正文。守本单读写/数据边界，禁读 z-mode 与未交办技能。写单禁转派，受阻附证据交回。
科研限主仓单主干，禁 `worktree`、并行分支与多实现竞稿，只验一个最简泛化假说。
Goal、唯一可验任务、原件与停线。自检默认只报异常。
```

## Local finish

主控最小核证，证据优先。直核变更边界（含已脏树禁改路径）、退出码、回执、核心指标和反例。同入口/输入/实现/判据且原件可核即复用，仅实跑缺项或失配的验收。交链接、命令/退出码、原件、未验项。大阶段落盘/压缩提醒另开会话。
