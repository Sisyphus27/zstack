# ARIS 交接

查论文前先读 `~/.codex/docs/literature-access.md`。日常走 `z-mode` + 项目 `verify-*`，ARIS 仅保留 `arxiv`、`semantic-scholar`、`openalex`、`novelty-check`、`experiment-audit`、`result-to-claim`，投稿写作与官方全自动循环按需开启。

## 启动前

读项目 `.aris/project-config.md` 通用及对应条款和当前客户端官方技能原文，保留原件与安装方式。父技能按预设、项目与本次覆盖项控制阶段、轮数和停止条件。局部请求只做对应环节。
选题用 `idea-discovery`，完整研究用 `research-pipeline`，实验衔接用 `experiment-bridge`，迭代审查用 `auto-review-loop`，完整写作用 `paper-writing`。按[模板](harness-t3.md#delegation)确认角色。

在可信项目根用项目解释器运行 `python -B "<ZMODE_DIR>/aris_check.py"` 加子命令。

- 评审前跑 `preflight 父技能 所需子技能 --allow 获准可用工具`，禁转派省略 `--allow`，续审加 `--continue-review`。调用者声明工具，按本次设置传官方路由参数。默认只验 Codex 项目布局，Antigravity 委派时仅说明执行端条件，原生或其他布局另核入口。
- 投稿另跑 `preflight paper-writing --submission --venue 会场`，按权限传参。未定会场仅影响投稿准备，自动写作依原授权与父流程。

## 接续与交付

- `receipt 路径…` 核记录。沿 `response_path` 查评审正文、原问题、版本、主对照与证据覆盖。缺正文标未核，审后诊断不计入原审，低置信或缺证不算反证。必要时用 `result-to-claim`。
- `run_state.py resume . 运行编号` 配合阶段门禁与暂停约定定位接续点。验收查原始裁决及独立性。交稿用 `receipt --verify 论文目录` 复核当前稿，保留警告、独立性与未决项。退出 0 仅表示所查范围无待核项，1 待核，2 输入或工具错误。
- 据成稿判断能否回答原问题。约定先看样张则交样等确认。复盘核对输出目录、采集覆盖和原始裁决，原始与派生事件只计一次。只读核查不启动流程或写状态。项目记录和 Wiki 遵守项目节点。
