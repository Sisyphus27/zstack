# z-mode

在 T3 的 Codex 或 Antigravity/Neon 里直接说目标。复杂任务由主控读原版剧本、列待办、按授权委派并核验结果。查数、问进度和明确小改直接处理。只问原因时只读。

## 三层分工

- [上游原件](vendor/pstack/source.json)固定 [pstack](https://github.com/cursor/plugins/tree/main/pstack) 的主控、worker、15 个剧本、24 条原则及相关技能，保留 [MIT 许可](vendor/pstack/LICENSE)。不要改写原件。
- [入口](skills/z-mode/SKILL.md)加载原件与[宿主映射](skills/z-mode/harness-t3.md)。开 PR 的步骤在本机核验交付。自动巡检、云端和 PR 流水线不启用。
- [共享覆写](skills/z-mode/overlay.md)限定授权、中文交互和科研对照。项目验收按项目规定执行，只有选用 ARIS 时才走[交接与回执检查](skills/z-mode/aris.md)。

两个客户端保留 13 个仅手动调用的快捷入口，如 `$in-your-own-words`、`$reflect`。同名外部技能仅在发生冲突的一端跳过。

## 离线安装与换机

用 Python 3.9+ 标准库在仓库根运行。Windows 可用 `py -3`，macOS 可用 `python3`。先用独立空目录试装。

```sh
python -B -m unittest discover -s tests -v
python -B install.py --home <临时用户目录> --dry-run
python -B install.py --home <临时用户目录>
```

正式部署前备份将要改动的文件。各机器获取同一版本代码，各自在本机执行 `python -B install.py --dry-run` 核对范围，确认后去掉 `--dry-run`。重装应写入 0 个文件。开新会话按[行为验收](tests/behavior.md)核对实际触发。

安装器校验清单、Git blob SHA1、入口、剧本和原则。原件部署到 `~/.pstack/`，双端按本机路径生成以下入口。规则文件只原地更新一行，保留硬链接，重复标记会中止。退出清单的技能文件仅在与旧清单哈希一致时移除。

| 客户端 | 技能 | 常驻规则 |
| --- | --- | --- |
| Codex | `~/.codex/skills/z-mode/` | `~/.codex/AGENTS.md` |
| Antigravity/Neon | `~/.gemini/config/skills/z-mode/` | `~/.gemini/GEMINI.md` |

## 更新上游与回滚

只有上游检查和同步需要访问 GitHub。

1. 运行 `python -B install.py --check`，查看上游完整提交号、已选文件变化、平台引用和路由缺口。
2. 运行 `python -B install.py --accept <40位提交号> --dry-run`。复核变更，尤其是权限、worker 覆写和新工具。结构校验不能判断全部指令语义。
3. 去掉 `--dry-run` 仅更新仓库内的 `vendor/pstack/`。新原件在内存通过校验后才写入。重跑测试、试装和受影响的行为场景，通过后再部署。
4. 回滚时从已核准的上一版本源码重新试装、部署。需要恢复本地规则时用备份原地写回，保留硬链接和无关修改。仅清理本次新增且经核对未被修改的受管文件，再开新会话复核。
