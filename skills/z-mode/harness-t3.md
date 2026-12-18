# 宿主映射

下表也适用于嵌套调用。只传当次工具支持的字段，不因省略字段扩大权限。

| 上游引用 | 本机做法 |
| --- | --- |
| `Read`、`Grep`、`Glob`、`/name` | 本机读文件或 `rg`。技能在 `<PSTACK_DIR>/skills/<name>/SKILL.md`，剧本在 `poteto-mode/playbooks/<name>.md`。相对链接从原件目录解析。 |
| `todolist`、`AskQuestion` | Codex 用 `update_plan`，Neon 用可用的计划工具，缺工具时在对话更新清单。只有主控能用本机提问工具。 |
| `Task`、`poteto-agent`、`generalPurpose` | 获准后同平台同设置用 `spawn_agent`。跨提供商、指定设置或后台任务用 `delegate_task`，首次先查 `orchestrator_capabilities`，按返回的 `next` 接收结果。 |
| `readonly`、`file_attachments`、`run_in_background` | 按权限设置角色，任务书列读写边界和文件路径。用宿主回传机制，不轮询 T3 委派。 |
| `pstack-models.mdc`、`setup-pstack`、模型名 | Codex 可直接执行。Neon 按 `codex-orchestration` 协调，实质任务默认交 `gpt-6.3-astra`。按当前授权和能力选档，不静默改派。 |
| `resume`、`agent-transcripts/` | 默认新开 `delegate_task` 或 `spawn_agent` 并传落盘路径。仅存活进程或隔离未落盘现场才用 `followup_task` 或 `t3_thread_send`。记录仅查获准的 `t3_thread_read`。 |
| `cloud`、`cloud_base_branch`、worktree | 跳过云端步骤。本机用 `shared`，写入分区，无法分开就串行。必须隔离而做不到时停该项。 |
| `control-ui`、`control-cli`、`typescript-best-practices` | 优先用项目 `.agents/skills/verify-*/SKILL.md` 和真实入口，TypeScript 另查项目规范与类型检查。 |
| `create-skill`、`.cursor/skills/` | Codex 用 `skill-creator`。项目技能放 `.agents/skills/`，仅按要求创建或维护验收。 |
| `deslop`、`no-comments` | 核对本次差异和项目格式规范，不批量删注释。 |
| `Opening a PR` | [本机交付](#local-finish) |
| 跳过剧本 | `babysit`、`shipping`、`autonomous-run`、`autopilot-full`、`autopilot-stack`、`worktree-cleanup` |
| PR 流水线、Bugbot、Automations、`/loop` | 跳过自动发布、巡检和唤醒，包括持续优化中的无人值守分支。缺口影响交付时用一句话说明。 |

## Delegation

按目标执行端直接复制对应路径（`worker.md` 始终在 `.pstack` 下，勿推算到 `z-mode/`）；跨机先核对目标机路径。另列所需技能与项目必检。

```text
Read <PSTACK_DIR>/skills/poteto-mode/worker.md before anything else.
再读目标端覆写与映射（覆写 worker.md 第 7–11 行）：Codex 用 <CODEX_ZMODE_DIR>/overlay.md 与 <CODEX_ZMODE_DIR>/harness-t3.md；Neon 用 <GEMINI_ZMODE_DIR>/overlay.md 与 <GEMINI_ZMODE_DIR>/harness-t3.md。
主控原件 <PSTACK_DIR>/skills/poteto-mode/SKILL.md。置顶契约路径、目标、最新纠正、角色、一手依据与产物。科研任务写明待检验命题、实际干预与会改变选择的结果。
PERSIST   写入白名单、可自主换法的范围与实测修订要求。
STOP-WHEN 本次达标即停的验收证据，以及明显微小或已闭环项的免检范围。科研须交付最窄可支持结论、反例与未隔离因素，仅完成回放、核账或制表不足以收口。
STOP      禁读禁写对象、禁止操作与必须交回的决定。
```

## Local finish

主控对照置顶契约逐一核验全部输出接口，核对差异和实物。修复须同入口复现并回归，重构核对行为等价，数字回查原始数据。交付可打开的成果并指出未验项。科研最终主张不得超出执行证据的归因边界，保留反例、指标口径与判别性下一步。完成大阶段或本会话发生过上下文压缩时，确认契约已落盘，末行提醒“主线契约已同步落盘，建议新开会话接续下一阶段。”

## 强制检查
| 规则 | 检查 |
| --- | --- |
| 路由、契约、禁旧续跑 | `install.py` 写入前拦截 |
| 项目契约与归因 | 项目 `verify-*` 脚本核验 |
| 实物与接续行为 | `tests/scenarios.py --check` 查实物，按 `tests/behavior.md` 核对轨迹和答复 |
