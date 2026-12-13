# pstack in T3 Code, Codex & Antigravity/Neon

pstack 原文使用 Cursor 名称。每个会话首次调用时读本页，按下表映射。
`<pstack>` 默认是 `~/.pstack`，安装位置是 `<PSTACK_DIR>`。
上游提供方法。平台约束、用户授权和项目规则决定能做什么。只传当前工具接受的字段。
缺少映射的 Cursor 字段就省略，说明影响。涉及必要验收时明确保留缺项。

## Tools

| Cursor | 本机 |
| --- | --- |
| `Task` | 同平台、同设置用可用的原生 subagent。T3 跨模型、指定设置或后台委派用 `delegate_task`，先按平台要求核对能力。 |
| `AskQuestion` | 用 `ask_question` 或当前提问工具。没有时简短提问，只问影响范围或授权的决定。 |
| `todolist`、复制步骤 | 用 `update_steps`、`update_plan` 或现有计划工具。没有时在对话中保留验收和当前步骤。 |
| 调用 `/name` 或某个 skill | 直接 `Read` `<pstack>/skills/<name>/SKILL.md`，相对引用从该文件所在目录解析。 |
| `playbooks/<name>.md` | 直接 `Read` `<pstack>/skills/poteto-mode/playbooks/<name>.md`，用完整原文。 |
| `Read`、`Grep`、`Glob` | 本机文件工具或终端读取、`rg` 检索。无需命令行包装器或斜杠命令。 |

## Subagent fields

| Cursor | 本机 |
| --- | --- |
| `generalPurpose`、`poteto-agent` | 获准委派时默认 fresh subagent。任务书首行明确读 `<pstack>/skills/poteto-mode/worker.md`，展开为绝对路径。 |
| `readonly: true` | 任务书写明只读和范围。讨论、审查不改业务代码，不编译、不跑实验。 |
| `readonly: false` | 明确允许写的文件、能跑的命令和禁止项。角色名称不授予权限。 |
| `environment: local/cloud` | 先查项目隔离规则。Ex_TAMP 禁用 linked worktree，T3 用 `isolation: "shared"`，并行写入分开文件。 |
| `cloud_base_branch` | 核对实际仓库、基线与已有改动。复用合适分支，建分支须用户明确同意。 |
| `run_in_background` | 只按当前平台支持的方式运行和接收完成通知，遵守已有监控约定。 |
| `resume` | 默认交给新上下文。依赖活动进程或难以搬移的现场时续用原执行者。 |
| `file_attachments` | 给最小一手依据的文件路径、定位和运行命令。 |

沿用 `worker.md` 的验收要求。任务书写原问题、最新纠正和可核验结果，分开授权内可换的方法与必停红线。
子代理只加载任务书点名的材料，不自行转派。主控复用有效证据，核对分歧和缺项，不额外加门槛。

## Models

| Cursor 角色 | 本机角色 |
| --- | --- |
| 协调、质疑、白话汇报 | 从 `gemini-4-neon` 进入时由 Neon 协调和把关。从 Codex 进入无需中转。 |
| 复杂实现、科研分析、实验、回归、长文 | 默认 `gpt-6.3-astra`，`max`，T3 服务档 `default`。耦合的设计、实施和验证由同一执行者完成。 |
| 备选执行 | `gpt-6.2-sol` 仅用于用户点名、明确要求加速或错峰分担低风险批跑。 |
| `interrogate`、第二意见 | 在授权内优先 Neon + Astra 跨模型。用同一问题、原始证据和反例入口，独立判断。 |
| 正式独立复核 | 按项目指定角色。全局默认用未参与实现的只读 Astra / `max`。同族如实披露。 |
| 固定模型、预算或回退链 | 以用户选择和当前规则为准。委派时明示模型、角色、强度。不可用时说明影响，不静默换模型或服务。 |

先自行验证。规定的独立审查照办，其他复核只针对仍会改变取舍的争议。
默认单人合作操作者，项目另有安全要求时从其约定。
P0/P1 需同时给出威胁模型内可达路径、实质影响和最小修法。证明假设内的逻辑反例仍为 P0。
区分可达但罕见的问题与越界篡改。无阻断项判 PASS，非阻断问题标 P2 并说明适用条件。
单测或复算已闭合就停。必要时最多一次 R2 只复验修复和直接回归，零实质增量即停，禁止自动 R3。

## Paths

| Cursor | 本机与项目真相源 |
| --- | --- |
| 插件、上游链接 | `<pstack>/source.json` 标明版本与范围。读本地原件，未收录的步骤按下表处理。 |
| `.cursor/skills/`、`~/.cursor/skills/` | 项目 `.agents/skills/`。个人主控在 `~/.codex/skills/z-mode/` 与 `~/.gemini/config/skills/z-mode/`。 |
| 常驻规则、模型规则 | `~/.codex/AGENTS.md` 或 `~/.gemini/GEMINI.md`，再核对项目 `AGENTS.md` 和适用的客户端补充。 |
| `recall`、`why`、`session-pickup` | 先查项目 `research-wiki/`、`SPEC.md`、`RESEARCH_BRIEF.md`、计划和 Git。回到原始产物与当前现场核实。 |
| 历史会话、决定日志 | 只用授权的当前上下文和项目记录。复用已有 tracker，不遍历私聊，不另建经验库。 |
| ARIS | 调用前读 `.aris/project-config.md` 与 `.agents/skills/<name>/SKILL.md`。科研协议、数据红线及验收优先。绝不改 ARIS 源码或 junction。 |

## Cursor-only features

遇到下列不可用或未授权的步骤，用一行说明“已跳过某步骤，原因是……”，继续独立可做的部分。
后续若依赖缺失的产物，指出哪个结论仍无法验证。禁止伪造结果或绕过授权。

| Cursor | 本机 |
| --- | --- |
| Bugbot | 跳过启动、配置和等待。已有评论按普通审查意见核实。 |
| Cursor Automations、`/loop`、`update_state` | 跳过专属自动化和唤醒，不自行加 Hook 或守护任务。 |
| Cloud Agent | 跳过云端机器与面板。已获准的本地分工按上表执行。 |
| `/deslop`、`control-ui`、`control-cli` | 跳过专属插件。用已有的检查工具验证实际行为，说明未覆盖之处。 |
| 默认开 PR、值守、自动合并 | 跳过默认发布步骤。未经明确授权不提交、不推送、不开 PR、不合并。 |
| `/setup-pstack`、Custom Mode、未收录技能 | 沿用常驻入口、现有工具和项目方法。只给自然语言用法，不要求另装插件。 |
