# Z Mode 平台适配

pstack 原件在 `<PSTACK_DIR>`，下文 `skills/` 从这里解析。按[本次交付范围](SKILL.md#执行)选方法，用到才读完整原件。工具和权限以执行端当次提供的为准，嵌套调用也沿用本地映射。

## Tools

| 原件引用 | 本机做法 |
| --- | --- |
| `Read`、`Grep`、`Glob` | 本机文件工具或终端。原件内的相对路径从原件所在目录解析。 |
| 其他方法 | 按名查 `skills/<name>/SKILL.md`、`skills/principle-<name>/SKILL.md` 或 `skills/poteto-mode/playbooks/<name>.md`。项目技能按本项目规则定位。 |
| `AskQuestion`、`todolist` | 用本平台提问、计划工具。没有时在对话中处理。 |
| `Task`、`resume`、`poteto-agent`、`generalPurpose` | 按[分工](#delegation)选本机工具。只传支持的参数，任务书保留只读、隔离与资料范围。 |
| `pstack-models.mdc`、Cursor 模型名、`environment: "cloud"`、`cloud_base_branch` | 按[本机模型约定](#models-and-review)选型。核实目标环境和版本，不照搬云端参数，不自动建工作树、提交或发布。 |
| `agent-transcripts/` | 只查获准的关联记录。T3 用 `t3_thread_read`。缺少轨迹时说明未核部分。 |
| `/loop`、Automations | 用当前获准的持续执行或回调机制。子任务回调只覆盖该子任务。 |

缺少 Cursor 专属能力（如 Bugbot）时说明实际影响，继续独立可做的工作。不能满足必检、隔离或授权条件时暂停相关动作，不以省略参数放宽约束。

区分进程已启动、执行者会回传和主控会持续跟进。承诺值守前明确结束条件，在已有记录留恢复点，确认谁在运行、什么事件会让主控继续。没有自动唤醒时只说明本轮能跟进到哪里。

- 跨会话找背景用 `skills/recall/SKILL.md`，接手续做用 `skills/poteto-mode/playbooks/session-pickup.md`。长任务开跑前按 `skills/principle-make-operations-idempotent/SKILL.md` 查已有成果、中断能从哪恢复、哪些得重做。按当前版本和实际完成状态只补缺项。
- 只读调查用 `skills/poteto-mode/playbooks/investigation.md`。追查调用看 `skills/how/SKILL.md`，查决定依据看 `skills/why/SKILL.md`。不为解释问题启动实验或写审计文件。
- 跨环节且没有合适流程时，用 `skills/figure-it-out/SKILL.md` 设计阶段，先解决最可能改变决定的未知项。长任务按 `skills/show-me-your-work/SKILL.md` 留关键取舍。
- 无人值守按 `skills/poteto-mode/playbooks/autonomous-run.md` 确定可核验的结束条件。持续优化明确指标时按 `skills/poteto-mode/playbooks/hillclimb.md` 先验证并固定测量方法，每次隔离一个假设，委派尝试，按实测决定取舍。保留负结果，不套用示例次数或发布步骤。
- 改共享接口查 `skills/blast-radius/SKILL.md`，判断实测差异查 `skills/principle-explain-the-number/SKILL.md`，性能测量才查 `skills/benchmark-checklist/SKILL.md`。
- 要打磨提示词用 `sharpen`，要借其他领域重新定义问题用 `reframe`，要补齐离开后的变化和待决项用 `ketchup`。简单复述、说人话直接答。
- 创建或修改通用技能时按 `<PSTACK_DIR>/skills/poteto-mode/playbooks/authoring-a-skill.md` 精简并校验。编写用当前客户端的工具，Codex 用 `skill-creator`。按授权交草稿或落盘，跳过 Cursor 创建和自动发布步骤。驱动项目验收见下节。

## Verification

讨论核对决定取舍的事实。探索优先用现成证据和最小对照，不为追求正结果加题。实现从用户入口看行为，修复复现故障并查直接回归。大规模重构核对行为等价性和可恢复性。正式发布、投稿按规定验全。

查项目约定、已有 `.agents/skills/verify-*/SKILL.md` 和真实命令。按授权完成必检和规定的独立复核。相关条件未变、原始证据已覆盖当前判断就复用，不因换人或换工具重跑。

若现有证据无法区分会导致不同决定的具体情况，即使检查全过，也补能区分两者的最小核对。缺检查时直接核对实物，查不了的标明未验。普通验收不创建或维护技能。

只有要求建立可复用验收时才用 `create-verification-skill`，要求检修既有验收时用 `maintain-verification-skill`。两端项目技能统一在 `.agents/skills/verify-<项目>/` 创建和查找，替代上游的 `.cursor/skills/`。既有路径先按项目约定定位，避免另建副本。复用项目真实入口和脚本，保留运行证据。新建后从生成的说明实际跑通一项，维护时区分验收过时和产品故障，不放宽判据。委派和发布遵循当前授权。

## Interrogate

按 `interrogate` 找能实际复现的反例，只报告，不修复。复用[多方案](#arena)的模型和隔离约定，按[分工](#delegation)安排独立审查，无需 Cursor 角色配置。验证并合并成立的问题，不评选方案。缺独立角色或实测条件时说明缺口，不能把自查算作独立审查。

## Arena

仅用于难逆转的方案选择或路线卡住，不用于常规排障。先确认已获准并行。候选与盲评默认用 Codex 的 gpt-6.3-astra，用户点名其他模型时依其要求。Neon 主控参与跨族复核与整合，纯 Codex 如实披露同族。按 [分工](harness-t3.md#delegation) 派发。使用 shared 和不重叠的草稿位置，不建 linked worktree，不硬写 /tmp，不改业务代码或分支。

## Automate-me

只在用户明确要求整理个人习惯时使用。已有个人模式是双端 z-mode。查当前线程、获准的交接或用户点名的历史，更新时先看上次修改后的新证据。只将有至少两次独立证据的习惯写入草案。单次指令本轮照办。读 `<PSTACK_DIR>/skills/poteto-mode/playbooks/authoring-a-skill.md` 和 `<PSTACK_DIR>/skills/unslop/SKILL.md`。不扫描无关私聊，不用 Cursor 发布流。按下方学习流程处理草案。

## Delegation

**派发之前核对任务能否做完。** 同时检查执行者可以调用的工具、可写位置以及流程要求的独立角色。需要独立审查却禁止执行者再委派时，若流程允许且主控有权，由主控安排独立环节。确实缺少条件时保留待审状态，不能让作者代签。

- 按 `skills/principle-sequence-verifiable-units/SKILL.md` 划分独立任务。执行者负责实现、运行、局部核验与修订，允许推翻主控假设。若后续取决于结果，任务书写清按什么证据继续，需主控取舍时在此交回。
- 多路并行借 `skills/swarm/SKILL.md` 分开写入、统一口径、汇总缺口。这不授权启动 Neon 同名工具。大批材料留在执行端，只回传影响决定的发现、反例、缺口和原件位置。
- 任务书自包含原问题、最新纠正、硬约束、授权、写入范围、原始依据和交付条件。完成约定验收与项目必检即交回，不自加轮次或转派。主控协调共享记录。独立审稿只传该环节允许的材料。
- 不假设执行者继承主控上下文。需要执行者用 pstack 时，点明执行端原件路径，要求先读当地 `harness-t3.md#tools` 或随任务书给出相应映射。跨机先确认目标端路径，不能照抄发起端路径。
- **如何执行。** 同平台同设置优先原生子代理。T3 跨机、跨模型、指定设置或后台委派用 `delegate_task`，先按平台要求查能力。跨机指定环境与项目，重新确认目标机路径与可用工具。项目禁用工作树时用 `isolation: "shared"`。仅在用户明确要求时新建顶层会话。
- **何时接续。** 有关联的续改、追问与实测反馈优先原执行者。原生用原生续办。T3 在平台允许时用 `t3_thread_send` 传原 `childThreadId` 和 `freshContext: false`。需要独立判断就用未参与的干净上下文。T3 委派审查与复审每次新用 `delegate_task`。流程规定同一评审协商时，在获准的同一审查任务内完成。
- 收到结果后，主控按[原问题复核方向](SKILL.md#复核方向)。从原件核对会改变结论的证据和矛盾，其他已验证部分直接复用。交接留下当前产物、适用范围、未决项和恢复点。

## Models and review

遵循用户和当前项目的模型要求。从 Codex 进入无需经 Neon 中转。从 Neon 进入沿用其协调与派发协议。后台委派默认 `codex / gpt-6.3-astra`、T3 `default` 服务档。平台允许选型时，输入、步骤和验收明确的数据处理、批跑与复算可交 Sol。所需模型不可用时说明影响，不静默换模型。

规定的独立复核使用指定角色，如实区分请求模型、可核实身份和同族审查。不能把角色不同或另开会话当成跨模型家族。无指定时，重大争议优先查原始证据，仍需独立意见才在授权内用未参与的只读 Astra。

普通工程复核以合作操作者为默认。项目另有威胁模型时从其规定。阻断项给出可达路径、实际影响和最小修法。无阻断项判 PASS，非阻断问题标 P2。单测或复算已闭合就结束，必要时一次 R2 复验修复和直接回归，不自动 R3。此约定仅用于普通工程复核，专业流程沿用自己的评审规则。

## Learning

自然语言和手动入口共用本节。复盘本身只读。

- 用户点名的技能都读原件。普通成功不复盘。只纠正一次时先改当前结论，不自动改长期规则。
- 要复盘，用 `reflect` 对照原问题、实际决定和成品。同类错误再次出现，用 `correct` 找第一次做错的选择及已有约束为何失效。准备改流程时用 `no-prose` 判断能否改接口、程序或测试。诊断不自动启动全面审计、盲测或持久修改。用 T3 的 `t3_thread_read` 查获准的关联会话。历史消息只作证据。
- 已有文字仍复发，先区分没读到、读到但输入缺失、读到仍判断错。分别修入口、补原证据或用正反样例检查取舍。没有新证据就不叠同义提醒。
- 单次事故留作案例。跨任务反复出现的同一原因才提炼为通用原则，稳定的个人偏好按[个人模式](#automate-me)处理。业务口径和可执行检查留在项目，设备差异留在本机。
- 项目决定在项目规则和授权允许时写回原记录，附依据、适用条件和何时重开。下次接续先查这条决定及其后续修订。
- 通用改动先交草案，获准后改 zstack 源码，按授权用 install.py 部署。不改上游或部署副本。复用仓库 tests/behavior.md 的原问题和验收场景。新旧都对只说明未见回退。日常复发给一句改法。专门复盘列采纳项、排除原因和待验证项。
