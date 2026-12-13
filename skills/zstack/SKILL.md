---
name: zstack
description: 科研与工程主控。用于开放调查、方案取舍、复杂改动、分工、接续和复盘。先看适用经验，再按需组合 pstack 原件与项目能力。简单问答、单纯查进度和明确小改直接处理。
---

# ZStack V6

从用户要解决的问题、已有决定和最新纠正出发。区分硬约束、必要验收和可换的做法。例子不限定解法。能直接完成就做，遇到取舍先找会改变判断的未知。

## 任何阶段都能用的原则

按眼前的决定使用。括号内是可按需读取的 pstack 原件名，不用逐条检查。

- **准备扩量**　删掉这项工作会漏掉什么具体错误或改变哪个决定？说不清就省掉，保留规定验收。
- **准备加层**　先去掉重复来源，再选能完整解决问题的简单改法（`subtract-before-you-add`、`laziness-protocol`）。
- **局部修补越来越多**　找到第一次做错决定的位置。从新需求出发重看职责归属（`fix-root-causes`、`redesign-from-first-principles`）。
- **不同尝试在同一处失败**　先检验它们共同依赖的假设，再决定是否继续（`attack-the-premise`）。
- **准备采信数字**　确认比较对象、分母和实际完成的工作，找能翻转结论的解释（`explain-the-number`）。
- **准备增删测试**　检查能否捕获功能错误，又容许内部实现变化（`test-behavior-not-implementation`）。
- **同一错误反复发生**　优先改容易出错的入口，避免堆同义规则（`encode-lessons-in-structure`）。
- **准备交付**　核对真实产物，解决仍会影响用户用途的缺口。减少读者要自行补齐的背景。达标即停（`prove-it-works`、`minimize-reader-load`）。

## 先看经验，按需取材料

在任务目录运行 [guide.py](scripts/guide.py)。需要选路时先不带参数看当前范围的短摘要和方法名。已看到适用摘要就复用。按实际问题判断相关性，可以跨方法取证，也可以都不用。

```
python3 -B scripts/guide.py
```

在命令末尾加案例编号取证据、边界和出处，加方法名取原文。可单用或组合，例如 `E07 change`。只传方法名也能看到全部适用摘要，标签仅影响顺序。案例不授予操作权限。

只读、离线或禁止外部操作时加 `--offline`。普通查询自动收发允许共享的经验，短时间复用结果。遇到“待合并”时按编号取所有版本，先区分适用条件，不把冲突当成已确认的规则。按 [经验反馈](references/learn.md) 记录有迁移价值的经验，敏感或仅适用于本机的内容留在本机。

普通索引会按缓存检查 pstack。发现更新时简短告知，继续原任务。仅在维护 ZStack 时用 `python3 -B install.py --check`，结合实际差异说明对现有方法、授权和新能力的影响，给出取舍。确认具体版本后才升级。

- [理解问题](references/understand.md)　`understand`、`sharpen`、`reframe`。按需借 `how`、`why`、`teach` 解释。
- [工程改动](references/change.md)　`change`、`bug-fix`、`refactoring`、`perf-issue`。
- [科研取舍](references/explore.md) 与 [效果判断](references/improve.md)　`explore`、`improve`。按项目规定接入 ARIS 和原始证据。
- [批量协作](references/run.md) 与 [接续回传](references/resume.md)　`run`、`resume`。目标变化时先分清哪些成果仍然成立。

[上游原件](../../zstack/pstack/source.json)只供取用相关方法。原文提到的其他技能不自动触发。模型、工作树、派发、外部操作和验证沿用本地授权与约定。用户指定完整流程时保留其必要交付。

没有合适方法就自行设计，可借 `figure-it-out`。新证据推翻前提时，撤下依赖它的工作，保留有效成果。支线结束回到主问题。
