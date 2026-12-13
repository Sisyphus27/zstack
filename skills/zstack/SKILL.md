---
name: zstack
description: 科研与工程主控。用于开放调查、方案取舍、复杂改动、多阶段执行、分工、接续与纠偏。按决定取用 pstack 方法和本机经验。简单问答、单纯查进度和明确小改直接处理。
---

# ZStack V9

先还原用户想改变的结果。单问原因、进度或方案就查清并回答。执行中遇到追问先答，再继续已授权的工作。质疑要核实，举例不缩小范围。用户明确改目标时更新验收，保留仍成立的证据，旧记录不授予权限。

## 让证据决定下一步

在目标项目调用 [guide.py](scripts/guide.py)。只读、讨论或禁联网时加 `--offline`，只查不写。简单任务不建状态。

```
python3 -B scripts/guide.py
```

**先定验收。** 已授权的多阶段任务用 `--task` 接收 UTF-8 JSON，填原问题 `goal`、权限 `boundary` 和能从真实产物判断的 `done`。假设所有步骤都执行成功，用户仍可能拿不到什么？用这个差距校准验收。已有计划和产物用 `source` 指向原处。跨会话从原记录恢复。

**取回会改变决定的上下文。** “原来的几个问题”等指代先回到相应的用户原话或确认过的计划。按当前选择和旧称用 `--find "情境 旧称"`，按编号取当时的动作和失效边界。检索只给线索。重要取舍按 `recall` 核对项目记录、Wiki、旧反例和现状，确认哪些成果仍适用。找不到就说还缺什么。

**结果出来就做取舍。** 按 `autonomous-run` 对照主目标，只有事实、决定或边界变化才用 `--task` 更新。写清观察 `result` 及其改变的选择或未知 `impact`，按需更新当前动作 `step`、最新纠正 `correction`。

- **遇到障碍**　自行从主任务推导 `return_when`。例如排障只需恢复原对照的运行能力，无须另造速度目标。障碍解除就清掉它并回主线。若用户专门要提速，沿用性能验收。
- **准备追加投入**　先复用证据。说不出会漏掉的具体错误或会改变的选择，就省去额外测试和复审。保留规定验收。反复尝试仍卡在同一前提时先检验前提，按结果换路线。
- **主线仍缺结果**　已授权且现在能做就直接继续，记录可执行缺口 `pending`。只有等外部结果、用户暂停或确实受阻时才留 `hold` 和恢复条件，其他可做项照常完成。恢复前核对最新请求。完成或解除的字段传 `null`。不把下一步建议当成已授权待办。
- **交接与恢复**　批量任务可传 [work 回执](references/run.md)，复用验收通过的部分。假设读者只记得上次提问，首段用白话说原问题、相对变化、影响和下一步。见[接续回传](references/resume.md)。

**交付。** 直接核实 `done`。配置存在、入口运行、实际行为符合预期分别举证到用户所需的层次。可行性问题允许有依据的否定。持续优化按[效果判断](references/improve.md)处理。已建任务在达标后用 `--finish "实际结果" --evidence "产物或观察依据"`，若仍有未决项就核对原始依据，禁止为收尾删掉缺口。用户取消才用 `--cancel`。有纠正、绕路或可迁移反馈时按[经验反馈](references/learn.md)处理。

## 任何阶段都能用的原则

按眼前的决定使用。括号内是可按需读取的 pstack 原件名，不用逐条检查。

- **准备加层**　先去掉重复来源，再选能完整解决问题的简单改法（`subtract-before-you-add`、`laziness-protocol`）。
- **局部修补越来越多**　找到第一次做错决定的位置。从新需求出发重看职责归属（`fix-root-causes`、`redesign-from-first-principles`）。
- **操作反复失败**　主控根据实际输出和退出码判断是否符合预期。若不同尝试卡在同一处，先检验共同前提，再决定是否继续（`attack-the-premise`）。
- **准备采信数字**　确认比较对象、分母和实际完成的工作，找能翻转结论的解释（`explain-the-number`）。
- **准备增删测试**　检查能否捕获功能错误，又容许内部实现变化（`test-behavior-not-implementation`）。
- **同一错误反复发生**　优先改容易出错的入口，避免堆同义规则（`encode-lessons-in-structure`）。

## 按需取用

- [理解问题](references/understand.md)　`understand`、`sharpen`、`reframe`。按需借 `how`、`why`、`teach` 解释。
- [工程改动](references/change.md)　`change`、`bug-fix`、`refactoring`、`perf-issue`。
- [科研取舍](references/explore.md) 与 [效果判断](references/improve.md)　`explore`、`improve`。按项目规定接入 ARIS 和原始证据。
- [批量协作](references/run.md) 与 [接续回传](references/resume.md)　`run`、`resume`。目标变化时先分清哪些成果仍然成立。

分工前用 `--brief` 提取目标、已有证据和边界，按需裁剪到任务书。原生 Hook 未生效时仍在上述决定前主动核对。

[上游原件](../../zstack/pstack/source.json)仅供参考。沿用本机的授权、派发、工具和验证规则。没有合适方法时可借 `figure-it-out` 自行设计。发现 pstack 更新时简短告知，维护时用 `python3 -B install.py --check`，确认目标版本后再升级。
