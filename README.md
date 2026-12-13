# ZStack V6

给 Codex 用的个人科研与工程工作流。沿用 V6 的决策原则，按问题取用案例、专项技能和选定的 [pstack](https://github.com/cursor/plugins/tree/main/pstack) 方法。只需 Python 3.9 及以上版本和 Git。仓库是私有的，先让 Git 能访问它。GitHub CLI 可选。

## 新电脑安装

保留独立的仓库目录，后续从这里升级。以下命令在用户目录或工作区运行一次。若这台机器用 SSH，克隆地址可换成 `git@github.com:Sisyphus27/zstack.git`。

**Windows PowerShell**

```powershell
git clone https://github.com/Sisyphus27/zstack.git
py -3 .\zstack\install.py
```

**macOS 或 Linux**

```sh
git clone https://github.com/Sisyphus27/zstack.git
python3 ./zstack/install.py
```

进入新的 Codex 会话或使用同一 Codex 环境的 T3 会话，输入 `$zstack 只读列出适用案例，再取 E07 和 refactoring`。应能看到通用案例和重构原文。若未刷新，重启该入口。

安装器会打印生效路径。新安装默认使用 `~/.agents/skills/zstack`。已有 Codex 安装沿用 `~/.codex/skills/zstack`。指定了 `CODEX_HOME` 时使用该目录下的 `skills/zstack`。只向生效的全局 `AGENTS.md` 或非空 `AGENTS.override.md` 合并 [触发规则](trigger.md)。已有自定义规则保留。替换前的文件保存在本机数据目录的 `backups/`。

## 本机项目和经验

下面的命令都在仓库根目录运行。Windows 把 `python3` 换成 `py -3`。有 Ex_TAMP 的设备可以在首次安装或之后绑定真实目录。

```sh
python3 install.py --project "Ex_TAMP=/实际的项目根目录"
```

Windows 示例为 `py -3 install.py --project "Ex_TAMP=D:\Projects\Ex_TAMP"`。绑定后仅在该目录及子目录增加 E05、E06。ARIS、研究资料、历史报告及项目工具由项目单独维护。

## 经验自动同步

每台电脑先安装或更新一次。日常由 Codex 按 [经验反馈](skills/zstack/references/learn.md) 保存有用的经验。数据存放在安装器打印的本机目录。

- **共享**　保存脱敏经验时先写 `outbox/`，随即尝试推送。普通案例查询从私有仓库 `main` 拉取[独立的经验文件](zstack/experiences/)，成功后缓存 10 分钟。新增或待发记录不等缓存。断网、无权限或并发冲突未解决时，下次普通查询再试。无需后台服务。
- **本机**　私有记录只进 `private/`。旧版 `local-cases.json` 和安装目录中有差异的旧案例继续在本机读取，不自动发送。项目目录、原始报告、脚本和待提交的工作区文件都不进同步提交。同编号的本机条目不会遮住共享条目。
- **冲突**　每个版本独立保存。内容和依据完全相同的记录收敛为一份。两台设备从同一版本分别修订或归档时，显示全部待合并版本。按证据整合时必须明确列出所依据的版本，未读到的修订仍保留。归档后仍可看历史。

在已安装的技能目录找到 `scripts/guide.py`。需要时直接让 Codex 执行以下操作。

| 参数 | 用途 |
|---|---|
| `--sync` | 立即收发，跳过缓存。只同步经验，不更新程序 |
| `--history E01` | 按原有适用范围查历史和各个版本号，不联网 |
| `--save` | 从标准输入接收一条 UTF-8 JSON，保存并尝试同步 |
| `--save --local` | 仅保存在本机，后续联网也不会上传 |
| `--save --based-on 版本号` | 提交完整修订，合并多个版本时重复指定 `--based-on` |
| `--offline` | 本次禁用联网。与 `--save` 合用时共享记录留待补传 |

经验只写抽象后的方法和脱敏证据。工具会拦截部分常见凭据和路径，无法自动判定全部敏感信息。拿不准时只留本机。限制网络可设置 `ZSTACK_OFFLINE=1`。若本机有不可外发的记录，务必在保存时加 `--local`。

同步使用保留的仓库目录和 Git 登录。只向指定的私有仓库推送待发文件，不改本地分支、工作树或暂存区。同步后本地分支可能落后于远端，修改核心代码前先快进拉取。移动仓库后重新安装即可刷新路径。

## 更新 ZStack

```sh
python3 install.py --update
```

从当前跟踪分支快进拉取，用更新后的安装器重新部署。修改共享技能时编辑本仓库的 [技能源码](skills/zstack/SKILL.md)，再运行 `python3 install.py`。安装目录里的共享文件会被新版本替换。

## 跟踪 pstack

[版本清单](zstack/pstack/source.json)固定上游提交、pstack 子目录和每份原件的 Git 哈希。当前包含 28 份方法和 [MIT 许可](zstack/pstack/LICENSE)。这些文件只作参考，保留本机授权和验证要求。

安装时会检查上游。日常无参数运行 `guide.py` 时也会检查 pstack，随后 24 小时复用本机缓存。上游检查只比较公开仓库目录，不向 pstack 发送案例、项目路径或任务文本。优先使用已登录的 `gh`，也可直接访问 GitHub 公开接口。网络失败照常读取本地原件。

1. 执行 `python3 install.py --check`。检查只读。它列出已选方法的差异、引用位置、相关案例和未选候选。让 Codex 结合当前需求判断是否值得升级。变更若涉及平台权限、外部依赖或已有方法被删除，先解决适配问题。
2. 需要额外方法时，在检查命令后加 `--include skills/<名称>/SKILL.md` 或 `--include skills/poteto-mode/playbooks/<名称>.md`，可重复指定。先阅读新增内容。
3. 确认后按输出运行 `python3 install.py --accept <完整提交号>`，保留已确认的 `--include` 参数。只更新仓库原件和清单，未选内容不会自动加入。若已选文件被删除或改名，工具会保留原版本。
4. 看 `git diff` 和 `git status`，核对受影响的案例。用 `python3 install.py` 部署，验证实际读取。确认发布后提交、推送。其他电脑执行 `--update` 即可跟进。
