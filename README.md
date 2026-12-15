# z-mode

在 T3、Codex 或 Antigravity/Neon 里直接说目标。主控按自然语言选择方法，无需记技能名。

- “查一下为什么导入变慢，先别改。” 只读排查，给证据和最小修法。
- “接着做上次的预测实验，沿用已批准的开发日。” 先核对协议、已有结果和停止条件。
- “只改这个标题。” 直接改。简单问答和单查进度也不启动复杂流程。

## 运行边界

| 部分 | 职责 |
| --- | --- |
| [Z Mode](skills/z-mode/SKILL.md) | 守住原目标与授权，按需选方法，核对成品，纠正复发的错误。 |
| [pstack 原件](vendor/pstack/source.json) | 固定 [cursor/plugins](https://github.com/cursor/plugins/tree/main/pstack) 的通用流程、原则和专项技能，保留 [MIT 许可](vendor/pstack/LICENSE)。按需直接读取全文。 |
| 项目 | 提供本项目的约定、原始证据、决定与适用范围。 |
| [平台适配](skills/z-mode/harness-t3.md) | 在当前客户端核对工具、权限和委派方式，换机时重新判断。 |
| [可选的 ARIS 交接](skills/z-mode/aris.md) | 用户或项目选用时读官方技能。由官方流程组织内部步骤、评审和验收。 |

只安装本仓库就能使用 Z Mode。没有 ARIS 的电脑照常写作、查资料和做工程。装了 ARIS 也可以直接改错字。要求完整官方选题但缺独立评审时，保留已做的梳理和恢复点，明确选题仍待审。不会自动安装 ARIS 或修改项目配置。

交付时分别看流程与实物。例如，论文的审计回执能说明检查范围，摘要和引言还要让读者读出科学发现。日常查数直接查来源和口径，性能测量才用性能清单。

## 采用 ARIS 的项目

直接说“核对上次的结论，看看能不能写进论文”或“按官方流程做完整选题”。主控按[交接约定](skills/z-mode/aris.md)调用[只读检查](skills/z-mode/aris_check.py)，无需记命令。它不启动模型、修改审查状态或更改授权。

| 时机 | 检查内容 | 仍需主控判断 |
| --- | --- | --- |
| 开始需要评审的阶段 | 本阶段指定的技能、官方审稿路由及工具、投稿核验环境 | 所需子技能、真实授权、可用模型与数据范围。投稿检查不会开启自动写作 |
| 接手续写或汇报 | 原始回执、正文位置、审计范围、审后补充、评审独立性和恢复策略 | 证据是否对应当前版本、是否暂停、能否回答原问题 |
| 复盘 | 项目采集摘要若列出来源，核对当前成果目录是否在内 | 缺失记录按项目入口补采；项目经验只留在本地 |

命令只用于复查。退出 0 表示所给范围未发现待核对项，1 表示需要查看输出，2 表示参数或工具出错。正式验收和恢复仍以选用的官方技能为准。Codex 配置检查使用 Python 3.11 及以上的 `tomllib`，旧版需人工核对。只在已信任的项目中运行其官方辅助程序。

## 可选的手动入口

日常直接说目标。发现错误先纠正手头工作，历史显示同类错误复发时，主控主动定位原因。也可以说“复盘这次工作”或在 Codex 输入 `$reflect`。按[学习流程](skills/z-mode/harness-t3.md#learning)复用项目已有记录，通用规则获批后才更新。学习依靠当前会话与获准读取的记录，没有后台进程或跨项目经验同步。

- 高频用法包括 `reflect`、`correct`、`no-prose`、`sharpen`、`reframe`、`interrogate`、`in-your-own-words`。
- 按需使用 `ketchup`、`bro`、`automate-me`、`arena`、`create-verification-skill`、`maintain-verification-skill`。

安装器在两端的 `z-mode` 旁生成 13 个薄入口，按需读取同一份 pstack 原件。自然语言和手动入口使用同一份[平台适配](skills/z-mode/harness-t3.md)。遇到同名外部技能会提示并跳过。Codex 端设置 `allow_implicit_invocation: false`，默认技能清单新增 0 项。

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

用 `python install.py --home <临时目录>` 试装。运行 `python -B -m unittest discover -s tests -v` 核验安装、入口指向和回执处理。改变工作流前先对照[原六项](tests/behavior.md#最初六个问题)，只选受影响的自然请求观察行为。明确区分程序能保证的输出、实际触发和长期效果。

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
