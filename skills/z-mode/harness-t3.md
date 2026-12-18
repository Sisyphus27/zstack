# 宿主映射

嵌套同规。只传支持字段，省略不扩权。

| 上游引用 | 本机做法 |
| --- | --- |
| `Read`、`Grep`、`Glob`、`/name` | 读文件或 `rg`。技能在 `<PSTACK_DIR>/skills/<name>/SKILL.md`，剧本在 `poteto-mode/playbooks/`。相对链接从原件解析。 |
| `todolist`、`AskQuestion` | Codex 用 `update_plan`，Antigravity 用计划工具，缺工具用对话。仅主控提问。 |
| `Task`、`poteto-agent`、`generalPurpose` | Codex 获准且同平台同设置用 `spawn_agent`。跨提供商、指定设置或后台用 `delegate_task`，首次查 `orchestrator_capabilities`，按 `next` 接收结果。 |
| `readonly`、`file_attachments`、`run_in_background` | 按权限定角色与读写边界，禁轮询 T3 委派。 |
| `pstack-models.mdc`、`setup-pstack`、模型名 | 按下列路由和授权选档。 |
| `resume`、`agent-transcripts/` | 默认新派并传产物路径。续用见[覆写](overlay.md)。获准用 `t3_thread_read` 查记录。 |
| `cloud`、`cloud_base_branch`、worktree | 跳过云端。用 `shared` 分区写入，冲突则串行。必需隔离不可用则停该项。 |
| `control-ui`、`control-cli`、`typescript-best-practices` | 用项目 `.agents/skills/verify-*/SKILL.md` 和真实入口，TypeScript 另查项目规范和类型。 |
| `create-skill`、`.cursor/skills/` | Codex 用 `skill-creator`。项目技能放 `.agents/skills/`，按授权维护验收。 |
| `deslop`、`no-comments` | 核差异和项目格式，不批量删注释。 |
| `Opening a PR` | [本机交付](#local-finish) |
| 跳过剧本 | `babysit`、`shipping`、`autonomous-run`、`autopilot-full`、`autopilot-stack`、`worktree-cleanup` |
| PR 流水线、Bugbot、Automations、`/loop` | 跳过自动发布、巡检、唤醒及无人值守优化。影响交付时简述。 |

- Antigravity 主控的实质子任务用 `delegate_task` 派 Codex，除用户点名外禁用原生子代理。Codex 写任务禁转派，只读经父任务书明文放行可用 `spawn_agent` 扇出 1 层、最多 3–4 路。
- 大上下文通读（全仓、长轨迹、多文献）及规格已定的编码、重构落地、测试和部署选 `gpt-6.2-sol`。开放科研建模、数学推导与反证、未知复杂根因、方案拍板前设计、独立冷审、`persistent` 或音频选 `gpt-6.3-astra`。图像图表和界面审阅选 `gpt-6.1-terra`，明确字段提取和格式清洗选 `gpt-6-luna`。推理按难度单选，常规 `high`/`xhigh`，攻坚和冷审 `max`。
- 速度独立于模型。每次 `delegate_task` 显式传 `serviceTier: "default"`，仅用户为本单点名 `fast` 或 `ultrafast` 才分别传 `serviceTier: "priority"` 或 `serviceTier: "ultrafast"`，禁延续前单提速。点名模型不支持所求档时报告，禁静默换模型或降档。
- `persistent` 须用户确认，锁定单一假设与达标即停线，连续 2 轮主指标无实质进展或同类失败达限即停。首次 `at capacity` 或明显卡死即告知，禁静默重试或换档。
- 派发后简报任务链接、模型与档位、读写隔离范围。

## Delegation

```text
Read <PSTACK_DIR>/skills/poteto-mode/worker.md before anything else.
再读目标端覆写与映射（覆写 worker.md 第 7–11 行）：Codex 用 <CODEX_ZMODE_DIR>/overlay.md 与 <CODEX_ZMODE_DIR>/harness-t3.md；Antigravity 用 <GEMINI_ZMODE_DIR>/overlay.md 与 <GEMINI_ZMODE_DIR>/harness-t3.md。
主控原件 <PSTACK_DIR>/skills/poteto-mode/SKILL.md。用户目标与最新纠正、现役唯一入口与可执行验收路径、角色、一手依据与产物。跨机核路径，列所需技能与项目必检。科研写明待检验命题、实际干预与会改变选择的结果。
PERSIST   写入白名单、可换法范围与实测修订要求。
STOP-WHEN 达标即停的验收证据及微小或已闭环项免检范围。科研须交付最窄可支持结论、反例与未隔离因素，仅完成回放、核账或制表不足以收口。
STOP      禁读禁写对象（默认锁定根 AGENTS.md、.agents/skills/verify-*/ 与核心契约测试为只读，防改裁判凑绿灯）、禁止操作与必须交回的决定。
```

## Local finish

主控对照用户目标与受保护的可执行验收测试逐一核验现役入口与全部必需输出，核对 git diff（确认裁判断言未被放宽）和原始数据。交付可打开的成果并指出未验项。科研最终主张不得超出执行证据的归因边界，保留反例、指标口径与判别性下一步。完成大阶段或发生过上下文压缩时，确认代码与验收已闭环落盘，末行提醒“当前阶段代码与验收已闭环落盘，建议新开会话接续下一阶段。”

## 强制检查
| 规则 | 检查 |
| --- | --- |
| 路由、代码即 Spec、禁旧续跑与文字契约 | `install.py` 写入前拦截 |
| 旧技能清退与 .t3 同源 | `install.py` 清理与校验 |
| 项目验收与归因 | 项目 `verify-*` |
| 实物、轨迹与答复 | `tests/scenarios.py --check` 和 `tests/behavior.md` |
