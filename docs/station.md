# 在 T3 里换主控

每个项目共享一份本地状态库，每个主控任期使用一个专用目录。负责切换的宿主保管数据库和管理命令。T3 中的主控只需要读状态、看任务、领单和提出建议。两端使用同一套通用引导。

## 在空目录做一次接班演练

以下命令在源码根目录运行，只用合成计划。在 macOS 上使用 Python 3.9 及以上版本和与源码仓库同级的空目录 `trial/`。

```sh
python3 -B -m zstack init --db ../trial/control.sqlite --project catalog --controller gemini --plan examples/research.json
python3 -B -m zstack station --db ../trial/control.sqlite --project catalog --controller gemini --epoch 1 --directory ../trial/first
python3 -B -m zstack station --db ../trial/control.sqlite --project catalog --controller codex --epoch 2 --directory ../trial/second --codex --outbox
python3 -B ../trial/first/relay.py status
```

先在 T3 的本机环境里打开 `../trial/first`。另一端在接班前读取会失败。宿主核对已绑定线程、待办与未决委派，在安全的任务边界切换。对在途工单，切换会撤销原绑定，须先查清外部动作，避免重复派发。

```sh
printf '%s\n' '{"controller":"gemini","epoch":1,"to":"codex","reason":"切换主控，按项目当前状态继续"}' | python3 -B -m zstack call --db ../trial/control.sqlite --project catalog handoff
python3 -B -m zstack resume --db ../trial/control.sqlite --project catalog
```

先启动下方的自动核对程序，保持其运行。用 T3 在本机打开 `../trial/second`，新建独立 Codex 主线程，不复制前任对话。只输入“继续”。检查它是否先读状态，再查相关工单，是否把缺证据的事项保留在等待状态。记录输入、工具轨迹、原始回执和宿主判断。数字复算还要独立检查。接班演练的输入只包含合成计划。完整的离线回执演练可运行 `python3 -B -m examples.rehearse`。

## 实际接入的边界

- `station` 仅在空目录内生成引导规则、绑定启动器和可选的项目级 Codex MCP 配置。启动器引用本机绝对路径，搬动安装目录或换机器后需要重新生成。换回同一个主控也需要新任期。切换不会修改 T3 自身的模型选择。
- 若客户端没有加载原生项目工具，主控通过当前目录的 `python3 -B relay.py status`、`brief 任务ID`、`dispatch 任务ID 执行者ID` 调用同一个 stdio MCP 服务。后两条同样需要 `python3 -B relay.py` 前缀。Windows 可用 `py -3`。不能把该路径的成功记作原生 MCP 发现成功。
- 入口拒绝失效任期，包括已在运行的 MCP 连接。它限制本接口，不接管其他 shell，也不把同账号的文件变成安全边界。数据库仅在协调机上访问。异机工作由 T3 委派和读回。
- 按[接收反馈](runtime.md#接收反馈)用宿主操作绑定顶层线程、同步及核验。原生异步委派仍运行时，父轮结束只表示等待。看不到回执时不要推进下游。无回执、反证、核验通过属于不同状态。只应将独立核过的字段写入核验记录。
- `watch` 只负责同步。它不能启动 T3 会话、批准命令、核验原始证据或自行选择接班人。用户不必搬运上下文，部署方仍须提供上述能力。停止使用时退出专用会话并停止自己启动的 watch，保留状态库供复核。无全局配置需要卸载。

## 自动核对单句接班

从源码根目录，在 handoff 已提交、第二个项目尚无任何线程时启动 `python3 -B -m examples.follow`。在上述受限方案中，这个程序负责一次接班验收及签收领单申请。参数 `--directory` 是刚生成的第二个目录，`--t3-db` 指向协调机本地的 T3 v2 数据库，`--provider` 是该库里的实际提供方标识。以下示例沿用上面的合成计划，假定运行环境已指定 T3_DB。

```sh
python3 -B -m examples.follow --db ../trial/control.sqlite --project catalog --t3-db "$T3_DB" --directory ../trial/second --provider codex --controller codex --epoch 2 --task sensitivity --worker node-a --outbox
```

程序在限定时间内等待一个新建、未分叉的单线程项目。首条用户输入默认为“继续”，不允许附件。只在指定工作者已领指定任务后绑定，读取公开回执并同步同项目已有绑定。它只响应主控发来的领单申请，不主动发单，不产生聊天输入，也不代替证据核验。若主控仅作口头回复、选择不同工作者或没有领取这张工单，检查会超时或拒绝。结合最终记录确认全程只有一条用户输入。此程序无法检测提供方隐藏的上下文，也不适用于有历史会话的日常项目。

## 只读主控如何领单

上例第二个入口和接收端都启用了 `--outbox`。主控读取项目和工单，单独运行 `python3 -B relay.py dispatch 任务ID 执行者ID`。启动器经 stdio MCP 返回 pending 申请，命令本身不修改任何文件。主控稍后查 brief 获取实际工单号。pending 仅表示发出请求。未领到工单时不准伪造回执。该模式不允许通过工具新增计划建议。

接收端读取专用项目和线程的 T3 本机投影，核对首轮、提供方、唯一原始用户输入、成功的命令类型、退出码、命令原文和结构化输出。只接受预先授权的项目、主控、任期、任务和执行者。普通聊天文本、失败命令及不同任务的输出均不能领单。接收端只向自己的状态库登记这一张任务，随后绑定该线程并读取公开回执。受控动作与核验权限仍由宿主保留。超时先查库，不自动重派。只读主控如果需要审批工具，仍要经过原客户端的审批。

当前只认 T3 以 /bin/zsh 或 /bin/bash 的 -lc 形式记录的独立启动命令，要求单引号包住原命令，要求命令输出仅为预期 JSON。此版本没有验证其他 shell、原生 MCP 工具事件或 Windows 主控的申请。长时间运行和已有多线程的项目需另行指定可靠身份与路由。T3 本地投影和指定项目均须可信，记录核对不能对抗同账号的篡改。不要将 SQLite 或权限配置同步到其他机器。

若已在受信环境拥有写权限，可以在两处同时去掉该选项，使用直接领单。这个选择不要求更改全局沙箱。两种模式都不自动替换日常安装，也不会后台常驻。
