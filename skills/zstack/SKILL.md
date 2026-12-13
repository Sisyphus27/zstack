---
name: zstack
description: 科研与工程主控。用于开放调查、方案取舍、复杂改动、多阶段执行、分工、接续与纠偏。按决定取用 pstack 方法和本机经验。简单问答、单纯查进度和明确小改直接处理。
---

# ZStack V8

先弄清用户想改变什么，看到什么才算完成。用最新纠正更新原目标，区分追加要求、举例、提问与撤销。讨论、问原因、查进度保持各自的范围。已获授权的常规步骤继续执行。

## 让证据决定下一步

在目标项目调用 [guide.py](scripts/guide.py)，参数接在下方命令后。只读、讨论或禁联网时加 `--offline`，只查不写。简单任务不建状态。

```
python3 -B scripts/guide.py
```

**开始与接续。** 已授权的多阶段任务用 `--task` 接收 UTF-8 JSON。只需 `goal` 原问题、`boundary` 权限边界、`done` 可观察的完成条件。用 `source` 指向已有计划或产物。状态按会话和项目隔离，仅供核对。信息已齐就复用，跨会话从原计划、进度和最新产物接起。

**有取舍时。** 先理解眼前要决定的事，再把用户的描述和可能的旧称一起交给 `--find "情境 旧称"`。摘要只提供线索，按编号取证据、当时的动作和失效边界。无关就跳过。重要问题未命中时按 `recall` 的思路查同项目的反例、Wiki 或原始产物。不要据此断言以前没做过。没有合适的方法可以自行设计。`--all` 列出全部活跃摘要和方法名。

**转向、扩量或复审前。** 问自己新证据会改变哪个决定，删掉这步会漏掉什么真实错误。沿用规定验收。已有证据能定夺时直接用，主控只重查影响选择的分歧。依 `autonomous-run` 的方法，每次支线写清 `return_when`，即什么障碍解除后回到哪项主工作。步骤改变时保留它，回主线时用 `{"return_when":null,"step":"接下来的主工作"}` 清除。没有支线就跳过。

**事实变化时。** 同一任务用 `--task` 只传变化。按需记录 `result` 实际观察、`impact` 对选择的影响或未知、`step` 当前动作、`correction` 最新纠正。不要逐条记流水账。恢复时先核对退出条件，已满足就回主问题。对离开现场的人，先用白话说明原问题、结果和影响，再交代下一步。参见[接续回传](references/resume.md)。

**交付时。** 对照 `done` 核实用户实际要用的产物。配置存在、入口运行、结果符合预期是不同层次的证据。缺证据就保留恢复点，说明能确认到哪一步。已建状态的任务达标后用 `--finish "实际结果" --evidence "产物或观察依据"` 清理。用户取消用 `--cancel`。有纠正、绕路、反例或可迁移的实际反馈时再按[经验反馈](references/learn.md)处理。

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
