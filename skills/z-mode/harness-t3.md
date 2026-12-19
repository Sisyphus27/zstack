# 宿主映射

嵌套同规。只传支持字段，省略不扩权。

| 上游引用 | 本机做法 |
| --- | --- |
| `Read`、`Grep`、`Glob` | 读文件或 `rg`。上游剧本在 `poteto-mode/playbooks/`。相对链接从原件解析。 |
| `todolist`、`AskQuestion` | Codex 用 `update_plan`，Antigravity 用计划工具，缺工具用对话。仅主控提问。 |
| `Task`、`poteto-agent`、`generalPurpose` | Codex 获准且同平台同设置用 `spawn_agent`。跨提供商、指定设置或后台用 `delegate_task`，首次查 `orchestrator_capabilities`，按 `next` 接收结果。 |
| `readonly`、`file_attachments`、`run_in_background` | 按权限定角色与读写边界，禁轮询 T3 委派。 |
| `pstack-models.mdc`、`setup-pstack`、模型名 | 按下列路由和授权选档。 |
| `resume`、`agent-transcripts/` | 默认新派并传产物路径。续用见[覆写](overlay.md)。获准用 `t3_thread_read` 查记录。 |
| `cloud`、`cloud_base_branch`、worktree | 跳过云端。用 `shared` 分区写入，冲突则串行。必需隔离不可用则停该项。 |
| `control-ui`、`control-cli`、`typescript-best-practices` | 用项目 `.agents/skills/verify-*/SKILL.md` 和真实入口。正式入口改名、改参数或迁产物格式时，核对并实跑受影响的验证步骤，说明或脚本失配如实报缺口。TypeScript 另查项目规范和类型。 |
| `create-skill`、`.cursor/skills/` | Codex 用 `skill-creator`。项目技能放 `.agents/skills/`。用户点名（如 `/maintain-verification-skill`）并授权写验收目录后才改验收技能。 |
| `deslop`、`no-comments` | 交付或提交前逐 diff 删可信内部路径的多余防御、冗余异常捕获、单调用转发层、无消费者死代码及无要求的总表和哈希核对。保留有意义的注释。 |
| `Opening a PR` | [本机交付](#local-finish) |
| 跳过剧本 | `babysit`、`shipping`、`autonomous-run`、`autopilot-full`、`autopilot-stack`、`worktree-cleanup` |
| PR 流水线、Bugbot、Automations、`/loop` | 跳过自动发布、巡检、唤醒及无人值守优化。影响交付时简述。 |

- Antigravity 主控的实质子任务用 `delegate_task` 派 Codex，除用户点名外禁用原生子代理。Codex 写任务禁转派，只读经父任务书明文放行可用 `spawn_agent` 扇出 1 层、最多 3–4 路。
- 大上下文通读（全仓、长轨迹、多文献）及规格已定的编码、重构落地、测试和部署选 `gpt-6.2-sol`。开放科研建模、数学推导与反证、未知复杂根因、方案拍板前设计、独立冷审、`persistent` 或音频选 `gpt-6.3-astra`。图像图表和界面审阅选 `gpt-6.1-terra`，明确字段提取和格式清洗选 `gpt-6-luna`。推理按难度单选，常规 `high`/`xhigh`，攻坚和冷审 `max`。
- 速度独立于模型。每次 `delegate_task` 显式传 `serviceTier: "default"`，仅用户为本单点名 `fast` 或 `ultrafast` 才分别传 `serviceTier: "priority"` 或 `serviceTier: "ultrafast"`，禁延续前单提速。点名模型不支持所求档时报告，禁静默换模型或降档。
- `persistent` 须用户确认，锁定单一假设与达标即停线，连续 2 轮主指标无实质进展或同类失败达限即停。首次 `at capacity` 或明显卡死即告知，禁静默重试或换档。
- 主控派发多文件实现、批量实验与深查，保留目标、待办和决定性核验。派发后简报链接、模型、档位与权限。

## Delegation

```text
Read <PSTACK_DIR>/skills/poteto-mode/worker.md before anything else.
再读目标端覆写与映射（覆写 worker.md 第 7–11 行）：Codex 用 <CODEX_ZMODE_DIR>/overlay.md 与 <CODEX_ZMODE_DIR>/harness-t3.md；Antigravity 用 <GEMINI_ZMODE_DIR>/overlay.md 与 <GEMINI_ZMODE_DIR>/harness-t3.md。
用户原目标与最新纠正、角色、改动范围、一手证据、正式入口和可执行验收。跨机核对路径。
PERSIST   写入白名单、可换法范围与实测要求。
STOP-WHEN 达标即停的验收证据。
STOP      禁读禁写对象、禁止操作和待交回决定。
```

普通编码或重构执行者带入 `<PSTACK_DIR>/skills/poteto-mode/SKILL.md`，取舍时读对应减法或边界叶原则。独立审查只传原目标、改动范围、一手证据和验证权限，省去预判修法和上轮评语。

## Local finish

交付可执行行为、正式产物或判断能否交付时，主控须实跑受影响的项目 `verify-*` 或既有可执行验收。仅入口、输入、实现和判据一致且原件可核时复用实跑证据。按目标核对差异，交付可打开的成果，写明实际命令、退出码、证据位置和未验项。真实大阶段落盘或发生上下文压缩时，按实际状态简短提醒新开会话。纯方案只报方案状态。
