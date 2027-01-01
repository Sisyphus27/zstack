# 日常入口统一分发

每台设备只登记一次。发布机审核并推送源码，再签名发布。已登录的用户每 15 分钟检查一次，离线或校验失败时沿用已装版本，下一次自动重试。入口可离线使用。设备不需要工作仓库、旧监控器、项目账本或 T3 服务。

## 发布一次

使用已审核的干净 `main`，核对远端、提交和发布机上已有的 Ed25519 公钥指纹。原私钥只留在发布机的 `~/.zstack/release-signing/release`。以下使用本项目的 SSH 地址。

```sh
/opt/homebrew/bin/python3 -I -S -B examples/daily_channel.py publish --origin git@github.com:Sisyphus27/zstack.git
```

一次原子推送写入 `deploy/daily` 和 `zstack-daily-<完整提交号>` 签名标签。客户端核对仓库、固定公钥、标签、提交及其与 `main` 和上次验收版本的祖先关系。单独推送源码不会触发安装。旧项目继续使用 `deploy/stable` 和自己的标签。

## 首次登记

使用经独立核对的发布版本源码、完整提交号和原公钥，不从待验证的发布中获取信任。需要 Python 3.9+、Git、支持 `ssh-keygen -Y` 的 OpenSSH，以及可非交互读取的原仓库地址。可用原 SSH 地址或 `https://github.com/Sisyphus27/zstack.git`。不要在地址中嵌入凭据。macOS 使用与现有指引相同的 Python 绝对路径。

首次只预览，核对提交号和待写数后在同一命令末尾加 `--apply`。已有固定目录的独立安装器与新版不同时，另传 `--adopt <已核实的旧安装器SHA256>`。旧版项目入口先按[切换说明](../README.md#日常安装)单独迁移。

```sh
python -I -S -B examples/daily_channel.py enroll --origin "<原仓库地址>" --public "ssh-ed25519 <原公钥正文>" --commit <40位提交号>
```

登记只分发 `~/.local/share/zstack-daily/` 下的安装器与 PStack 原件、`~/.local/share/zstack-daily-update/` 下的两个更新脚本，以及日常安装管理的双端入口。个人文字、外部快捷入口和共享硬链接沿用各机现状。ARIS 原生仓库、项目选择、T3 配置和旧项目均独立维护。

## 启用系统定时检查

先用实际登录用户运行下方对应平台的命令。只创建一次，遇到重名先核实。更新时沿用当前用户权限，不需要后台模型会话。

### Windows PowerShell

```powershell
$ErrorActionPreference = 'Stop'
$name = 'ZStack-Daily-Update'
$dir = Join-Path $HOME '.local\share\zstack-daily-update'
$client = Join-Path $dir 'daily_channel.py'
$python = (Get-Command python.exe).Source
$windowless = Join-Path (Split-Path $python) 'pythonw.exe'
if (!(Test-Path -LiteralPath $windowless -PathType Leaf)) { throw 'pythonw missing' }
$verified = & $python -I -S -B -X utf8 $client check | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$verified.commit -or $verified.pending -ne 0) { throw 'check failed' }
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$action = New-ScheduledTaskAction -Execute $windowless -WorkingDirectory $dir -Argument ('-I -S -B -X utf8 "' + $client + '" update')
$login = New-ScheduledTaskTrigger -AtLogOn -User $user
$interval = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(15) -RepetitionInterval (New-TimeSpan -Minutes 15)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { throw 'task exists' }
Register-ScheduledTask -TaskName $name -Action $action -Trigger @($login, $interval) -Settings $settings -Principal $principal
Start-ScheduledTask -TaskName $name
```

使用 `Get-ScheduledTaskInfo -TaskName ZStack-Daily-Update` 查看最近结果，完成后应为 0。使用 `Disable-ScheduledTask -TaskName ZStack-Daily-Update` 暂停，`Enable-ScheduledTask` 恢复。

### macOS

```sh
/opt/homebrew/bin/python3 -I -S -B - <<'PY'
import json, os, plistlib, subprocess
from pathlib import Path
home = Path.home()
name = 'com.zstack.daily-update'
args = ['/opt/homebrew/bin/python3', '-I', '-S', '-B', '-X', 'utf8',
        str(home / '.local/share/zstack-daily-update/daily_channel.py')]
check = json.loads(subprocess.check_output(args + ['check']))
if not check.get('commit') or check['pending']:
    raise SystemExit('check failed')
scope = f'gui/{os.getuid()}'
plist = home / 'Library/LaunchAgents' / (name + '.plist')
plist.parent.mkdir(exist_ok=True, parents=True)
with plist.open('xb') as f:
    plistlib.dump(dict(Label=name, ProgramArguments=args + ['update'], RunAtLoad=True,
                      StartInterval=900, ProcessType='Background',
                      EnvironmentVariables={'PATH': '/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin'}), f)
subprocess.run(['launchctl', 'bootstrap', scope, str(plist)], check=True)
PY
```

用 `launchctl print gui/$(id -u)/com.zstack.daily-update` 核查最近退出码。用 `launchctl bootout gui/$(id -u)/com.zstack.daily-update` 暂停当前会话，长期暂停另将对应 plist 移出 LaunchAgents。恢复时放回并用 `launchctl bootstrap` 重新加载。

## 验收与恢复

用相同解释器运行 `python -I -S -B ~/.local/share/zstack-daily-update/daily_channel.py check` 查看已验签的通道提交和待写数。PowerShell 用 `"$HOME/.local/share/zstack-daily-update/daily_channel.py"`。将 `check` 换成 `update` 可立即更新。预览和检查会刷新私有 Git 缓存。成功后再次检查应为 `pending=0`，再开新会话核对两端方法索引和 ARIS 定位。

`~/.local/state/zstack-daily/channel/active.json` 记录本机上次成功版本。写入前在同目录的 `before-*/` 中保存改动前的文件及 `manifest.json`。写入异常时尝试回退。遇到本地定制、缺失或中断，先暂停任务，核对摘要和个人改动，再按清单恢复对应文件，保留共享文件硬链接。备份可能含个人规则，只保留在本机。全局撤回版本时，将修正作为新提交审核并重新签名发布，避免回退通道指针。
