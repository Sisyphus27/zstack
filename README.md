# z-mode

在 T3、Codex 或 Antigravity/Neon 里直接说目标。主控按自然语言选择方法，无需记技能名。

- “查一下为什么导入变慢，先别改。” 只读排查，给证据和最小修法。
- “接着做上次的预测实验，沿用已批准的开发日。” 先核对协议、已有结果和停止条件。
- “只改这个标题。” 直接改。简单问答和单查进度也不启动复杂流程。

## 四层分工

| 层 | 职责 |
| --- | --- |
| [pstack 原件](vendor/pstack/source.json) | 固定 [cursor/plugins](https://github.com/cursor/plugins/tree/main/pstack) 的通用流程、原则和专项技能，保留 [MIT 许可](vendor/pstack/LICENSE)。按需直接读取全文。 |
| [平台适配](skills/z-mode/harness-t3.md) | 把 Cursor 的工具、委派、模型、路径和专属能力映射到本机。 |
| [常驻主控](skills/z-mode/SKILL.md) | 根据用户意图选择流程、核实证据、回到原问题验收。 |
| 项目本体 | 项目规则、`SPEC.md`、`research-wiki/`、当前计划和实测产物决定研究边界。ARIS 仍用 `.aris/project-config.md` 和 `.agents/skills/`。 |

科研由项目协议主导。工程方法用于验证具体风险，探索时不强制测试先行或拆 PR。决定和经验沿用现有项目记录。

## 可选的手动入口

日常直接说目标即可。发现错误先纠正手头工作；同类错已有两次实证时，主控应主动给出防复发建议。也可以说“复盘这次工作”或在 Codex 输入 `$reflect`。长期修改按[同一流程](skills/z-mode/harness-t3.md#learning)先提案、获批后实施。

- 高频用法包括 `reflect`、`correct`、`no-prose`、`sharpen`、`reframe`、`interrogate`、`in-your-own-words`。
- 按需使用 `ketchup`、`bro`、`automate-me`、`arena`、`create-verification-skill`、`maintain-verification-skill`。

安装器在两端的 `z-mode` 旁生成 13 个薄入口，按需读取同一份 pstack 原件。遇到同名外部技能会提示并跳过。Codex 端设置 `allow_implicit_invocation: false`，默认技能清单新增 0 项。

## 安装或迁移

在本仓库运行，使用 Python 3.9+ 标准库。Windows 可用 `py -3`，macOS 和 Linux 可用 `python3`。

```sh
python install.py --dry-run
python install.py
```

安装全程离线。先校验所有 Git blob SHA1，再把原件同步到 `~/.pstack/`。两个客户端各安装一份 `z-mode`，并在规则中原地更新一行入口。保留硬链接和其他规则。

| 客户端 | 技能目录 | 常驻规则 |
| --- | --- | --- |
| Codex | `~/.codex/skills/z-mode/` | `~/.codex/AGENTS.md` |
| Antigravity / Neon | `~/.gemini/config/skills/z-mode/` | `~/.gemini/GEMINI.md` |

迁移时移除双端旧技能 `skills/zstack/`，也识别 V11 新装时放在 `~/.agents/skills/zstack/` 的入口。只清理 Codex `hooks.json` 中带 `--zstack-v7` 的处理器。旧数据 `~/.codex/zstack/` 整体移至同级 `zstack-v11-archive/`，不覆盖已有归档。安装后开新会话加载规则。

用 `python install.py --home <临时目录>` 试装。运行 `python -B -m unittest discover -s tests -v` 验证安装、迁移与修复，测试只用临时目录。改过工作流时，另按[实际任务验收](tests/behavior.md)检查自然请求下的行动和交付。

## 跨设备同步与更新上游

通用底座（`vendor/pstack/`、`skills/z-mode/`、`install.py`）以本仓库为唯一源码真源，不直接手改 `~/.codex/skills/` 或 `~/.gemini/config/skills/` 的部署副本；项目专属规则与校验脚本留在各自项目仓库内。任何机器改完通用底座并推送后，其他机器拉取更新并重跑 `python install.py` 即可双端对齐：

```sh
git pull --ff-only
python install.py
```

只有以下上游同步命令访问 GitHub。若已安装 `gh` 则优先使用，否则直接请求公开 API。

1. `python install.py --check` 只读比较 GitHub 的 `main` 与清单，列出完整提交号和已选文件的变化。
2. 用 `python install.py --accept <完整提交号> --dry-run` 预览。去掉 `--dry-run` 后只更新仓库中的 `vendor/pstack/`。仅同步清单范围，已选文件缺失会停止。
3. 核对差异后重新运行 `python install.py` 部署。同步不改主控、适配页或项目文件。
