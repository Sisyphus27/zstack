---
name: zstack
description: 科研与工程主控。用于开放调查、方案取舍、复杂改动、多阶段执行、分工、接续与纠偏。按决定取用 pstack 方法和本机经验。简单问答、单纯查进度和明确小改直接处理。
---

# ZStack V7

先用一句话说清用户想改变什么、怎么证明完成。沿用已确认的目标、边界和最新纠正。区分新增要求、举例、提问与撤销。已获授权的常规步骤继续执行。讨论、问原因、查进度保持各自的范围。

## 在决定发生时用

在当前项目目录调用 [guide.py](scripts/guide.py)，下文参数追加在这条命令后。只读、讨论或禁联网时加 `--offline`，只查询，不写状态。

```
python3 -B scripts/guide.py
```

- **需要取舍时**，用 `--find "这个决定和可能失败的地方"` 找适用案例。无参数返回当前状态、少量摘要和方法名。看过的摘要可复用。用编号或方法名读详情，`--all` 可查全部活跃摘要。按实际问题选择，允许跨方法，也可都不用。
- **已授权的多阶段执行**，开始时用 `--task` 从标准输入提交一个简短的 UTF-8 JSON 对象。字段为 `goal` 原问题、`boundary` 允许做什么和不能碰什么、`done` 可核实的完成条件。用 `source` 指向已有计划或 Tracker，避免另写过程日志。简单任务跳过。
- **转向、派发、接续前**，确认当前动作能改变哪个决定。只在状态真变时更新 `--task`，保留上述三项，按需加 `step` 当前动作、`return_when` 支线退出条件、`correction` 最新纠正。瓶颈解除就回主问题。历史状态只作线索，不能扩大权限。Hook 未生效时也按这些节点主动核对。
- **交付前**，从真实产物核对原问题。出现纠正、绕路、重复失败、验收漏检、子代理带回新发现，或已有经验改变了取舍时，按[经验反馈](references/learn.md)判断是否值得留用。已建状态的任务完成或取消时用 `--finish` 收口。暂停时保留恢复点。没有新证据就直接结束。

## 任何阶段都能用的原则

按眼前的决定使用。括号内是可按需读取的 pstack 原件名，不用逐条检查。

- **准备扩量**　删掉这项工作会漏掉什么具体错误或改变哪个决定？说不清就省掉，保留规定验收。
- **准备加层**　先去掉重复来源，再选能完整解决问题的简单改法（`subtract-before-you-add`、`laziness-protocol`）。
- **局部修补越来越多**　找到第一次做错决定的位置。从新需求出发重看职责归属（`fix-root-causes`、`redesign-from-first-principles`）。
- **操作反复失败**　主控根据实际输出和退出码判断是否符合预期。若不同尝试卡在同一处，先检验共同前提，再决定是否继续（`attack-the-premise`）。
- **准备采信数字**　确认比较对象、分母和实际完成的工作，找能翻转结论的解释（`explain-the-number`）。
- **准备增删测试**　检查能否捕获功能错误，又容许内部实现变化（`test-behavior-not-implementation`）。
- **同一错误反复发生**　优先改容易出错的入口，避免堆同义规则（`encode-lessons-in-structure`）。
- **准备交付**　核对真实产物，解决仍会影响用户用途的缺口。减少读者要自行补齐的背景。达标即停（`prove-it-works`、`minimize-reader-load`）。

## 按需取用

- [理解问题](references/understand.md)　`understand`、`sharpen`、`reframe`。按需借 `how`、`why`、`teach` 解释。
- [工程改动](references/change.md)　`change`、`bug-fix`、`refactoring`、`perf-issue`。
- [科研取舍](references/explore.md) 与 [效果判断](references/improve.md)　`explore`、`improve`。按项目规定接入 ARIS 和原始证据。
- [批量协作](references/run.md) 与 [接续回传](references/resume.md)　`run`、`resume`。目标变化时先分清哪些成果仍然成立。

分工前可用 `--brief` 提取目标和共同边界，裁剪后写入任务书。长任务恢复时先用白话交代原问题和结果，再给证据、限制和未决问题。

[上游原件](../../zstack/pstack/source.json)仅供参考。沿用本机的授权、派发、工具和验证规则。没有合适方法时可借 `figure-it-out` 自行设计。发现 pstack 更新时简短告知，维护时用 `python3 -B install.py --check`，确认目标版本后再升级。
