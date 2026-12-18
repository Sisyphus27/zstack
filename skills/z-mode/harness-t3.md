# 宿主映射

嵌套调用同样适用。只传支持的字段，省略不扩权。

| 上游引用 | 本机做法 |
| --- | --- |
| `Read`、`Grep`、`Glob`、`/name` | 本机读文件或 `rg`。技能在 `<PSTACK_DIR>/skills/<name>/SKILL.md`，剧本在 `poteto-mode/playbooks/<name>.md`。相对链接从原件目录解析。 |
| `todolist`、`AskQuestion` | Codex 用 `update_plan`，Antigravity 用计划工具，缺工具时在对话更新。仅主控可提问。 |
| `Task`、`poteto-agent`、`generalPurpose` | Codex 主控获准且同平台同设置用 `spawn_agent`。跨提供商、指定设置或后台任务用 `delegate_task`，首次先查 `orchestrator_capabilities`，按 `next` 接收结果。 |
| `readonly`、`file_attachments`、`run_in_background` | 按权限设角色，列读写边界与路径，不轮询 T3 委派。 |
| `pstack-models.mdc`、`setup-pstack`、模型名 | 按下列路由与当前授权选档。 |
| `resume`、`agent-transcripts/` | 默认新派并传落盘路径。仅存活进程或隔离未落盘现场用 `followup_task` 或 `t3_thread_send`。获准后用 `t3_thread_read` 查记录。 |
| `cloud`、`cloud_base_branch`、worktree | 跳过云端步骤。本机用 `shared`，写入分区，无法分开就串行。必须隔离而做不到时停该项。 |
| `control-ui`、`control-cli`、`typescript-best-practices` | 优先用项目 `.agents/skills/verify-*/SKILL.md` 和真实入口，TypeScript 另查项目规范与类型检查。 |
| `create-skill`、`.cursor/skills/` | Codex 用 `skill-creator`。项目技能放 `.agents/skills/`，仅按要求创建或维护验收。 |
| `deslop`、`no-comments` | 核对本次差异和项目格式规范，不批量删注释。 |
| `Opening a PR` | [本机交付](#local-finish) |
| 跳过剧本 | `babysit`、`shipping`、`autonomous-run`、`autopilot-full`、`autopilot-stack`、`worktree-cleanup` |
| PR 流水线、Bugbot、Automations、`/loop` | 跳过自动发布、巡检和唤醒，包括持续优化中的无人值守分支。缺口影响交付时用一句话说明。 |

- Antigravity 主控的实质子任务（实现、排障、实验、文献、重构规划、独立冷审、验证技能并行核查）一律用 `delegate_task` 派 Codex，除用户点名外禁用原生子代理。Codex 执行端写任务禁转派，纯只读须父任务书明文放行才可用 `spawn_agent` 扇出 1 层、最多 3–4 路。
- 默认 `gpt-6.3-astra`、`serviceTier: "default"`。常规明确任务用 `high`，开放建模、复杂根因、核心长文、独立冷审用 `max`。用户点名 `astra fast` 或 `fast` 传 `serviceTier: "priority"`。`gpt-6.2-sol` 仅限点名、`ultrafast` 或错峰低风险批跑，看图用 `gpt-6.1-terra`，纯提取用 `gpt-6-luna`。
- `persistent` 须用户确认，锁定单一假设与达标即停线，连续 2 轮主指标无实质进展或同类失败达限即停。首次满载（`at capacity`）或明显卡死立即告知用户，禁静默重试或擅自换档。
- 每次 `delegate_task` 后简报子任务链接、模型档位（含是否 priority）和读写隔离范围。

## Delegation

按执行端复制路径，跨机先核实。`worker.md` 始终在 `.pstack` 下。另列所需技能与项目必检。

```text
Read <PSTACK_DIR>/skills/poteto-mode/worker.md before anything else.
再读目标端覆写与映射（覆写 worker.md 第 7–11 行）：Codex 用 <CODEX_ZMODE_DIR>/overlay.md 与 <CODEX_ZMODE_DIR>/harness-t3.md；Antigravity 用 <GEMINI_ZMODE_DIR>/overlay.md 与 <GEMINI_ZMODE_DIR>/harness-t3.md。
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
| 旧独立技能清退与 .t3 同源链接 | `install.py` 自动清理与同源校验 |
| 项目契约与归因 | 项目 `verify-*` 脚本核验 |
| 实物与接续行为 | `tests/scenarios.py --check` 查实物，按 `tests/behavior.md` 核对轨迹和答复 |
