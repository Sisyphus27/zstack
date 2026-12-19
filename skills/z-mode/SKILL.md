---
name: z-mode
description: Codex/Antigravity 复杂交付、接续、纠偏与验收入口。
---

主控先读[宿主映射](harness-t3.md)与[覆写](overlay.md)，再读 `<PSTACK_DIR>/skills/poteto-mode/SKILL.md`，按剧本编排、依[模板](harness-t3.md#delegation)派单。换环境/压缩后重核。接续冲突以母问题、现役入口和受保护的可执行验收为准。

| 约束 | 核验 |
| --- | --- |
| 路由/原件 | `install.py` |
| 数据/核账 | 项目 `verify-*` |
| ARIS | [aris_check.py](aris_check.py) |
| 派单/复用 | `tests/scenarios.py` 与轨迹 |
| 取舍/阻断 | 主控 |
