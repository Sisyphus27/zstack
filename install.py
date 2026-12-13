"""Install or update ZStack for the current Codex user, with no third-party packages."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
from skills.zstack.scripts import experiences, pstack, upstream

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "skills/zstack"
DATA = ROOT / "zstack"


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def command(path):
    if os.name == "nt":
        def quote(arg):
            return "'" + str(arg).replace("'", "''") + "'"
        return f"& {quote(sys.executable)} -B {quote(path)}"
    return shlex.join([sys.executable, "-B", str(path)])


def merge_trigger(codex, skill, config):
    path = codex / "AGENTS.override.md"
    if not path.exists() or not path.read_bytes().strip():
        path = codex / "AGENTS.md"
    text = path.read_bytes().decode("utf-8") if path.exists() else ""
    trigger = (ROOT / "trigger.md").read_text(encoding="utf-8").strip()
    if any(c in skill.as_posix() for c in " ()"):
        trigger = re.sub(r"\((@SKILL@/[^)]+)\)", r"(<\1>)", trigger)
    trigger = trigger.replace("@SKILL@", skill.as_posix())
    previous = config.get("trigger")
    if previous and previous in text.splitlines():
        text = text.replace(previous, trigger, 1)
    elif any(line.startswith("- **ZStack。**") for line in text.splitlines()):
        if trigger not in text:
            print(f"保留已有的 ZStack 自定义规则，请核对链接 {path}")
    else:
        newline = "\r\n" if "\r\n" in text else "\n"
        text += (newline if text and not text.endswith("\n") else "") + trigger + newline
    config["trigger"] = trigger
    return path, text.encode()


def configure_hooks(codex, skill, enabled):
    # Never change hook trust. Only update handlers installed by ZStack.
    path = codex / "hooks.json"
    previous = path.read_bytes() if path.exists() else b"{}"
    config = json.loads(previous)
    hooks = config.setdefault("hooks", {})
    args = [sys.executable, "-B", str(skill / "scripts/workflow.py"), "--zstack-v7"]
    cmd = subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args)
    events = {"SessionStart": "^(compact|resume)$", "UserPromptSubmit": "",
              "SubagentStart": "", "SubagentStop": "", "Stop": ""}
    # Also remove the old ZStack PostToolUse handler on upgrade.
    for name in (*events, "PostToolUse"):
        groups = []
        for group in hooks.get(name, []):
            others = [h for h in group["hooks"] if not h.get("command", "").endswith(" --zstack-v7")]
            if others:
                groups.append({**group, "hooks": others})
        if enabled and name in events:
            group = {"hooks": [{"type": "command", "command": cmd, "timeout": 5}]}
            if events[name]:
                group["matcher"] = events[name]
            groups.append(group)
        if groups:
            hooks[name] = groups
        else:
            hooks.pop(name, None)
    if config == json.loads(previous) or (not path.exists() and not enabled):
        return {}
    return {path: encode(config)}


def legacy_cases(path, projects):
    if not path.exists():
        return []
    entries = json.loads(path.read_bytes())
    for case in entries:
        for name, root in projects.items():
            if case["scope"] == root:
                case["scope"] = name
                case["source"] = case["source"].replace(root + "/", name + "/")
    return entries


def locations():
    codex = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()
    # Keep an existing Codex install in place. Use the user skill directory for new installs.
    home = codex if os.getenv("CODEX_HOME") or (codex / "skills/zstack").exists() else Path.home() / ".agents"
    return codex, home


def install(projects, offline, hooks=None):
    codex, home = locations()
    skill = home / "skills/zstack"
    data = home / "zstack"
    if skill.resolve() == SOURCE or data.resolve() == DATA:
        raise ValueError("请将仓库克隆到独立目录，避免在源码里写入本机设置")
    settings = data / "local.json"
    config = json.loads(settings.read_bytes()) if settings.exists() else {"projects": {}}
    config.pop("repo", None)
    if hooks is not None:
        config["hooks"] = hooks
    for item in projects:
        name, sep, directory = item.partition("=")
        root = Path(directory).expanduser().resolve()
        if not name or name == "*" or not sep or not directory or not root.is_dir():
            raise ValueError(f"项目使用 名称=已有目录，收到 {item!r}")
        config["projects"][name] = root.as_posix()

    rules, text = merge_trigger(codex, skill, config)
    files = {settings: encode(config)}
    use_hooks = config.get("hooks", True)
    files.update(configure_hooks(codex, skill, use_hooks))
    local = data / "local-cases.json"
    if not local.exists():
        old = codex / "reports/zstack/cases.json"
        files[local] = encode(legacy_cases(old, config["projects"]))

    pin = DATA / "pstack/source.json"
    files[data / "pstack/source.json"] = pin.read_bytes()
    for name, sha in json.loads(pin.read_bytes())["blobs"].items():
        content = (pin.parent / name).read_bytes()
        upstream.verify(content, sha, name)
        files[data / "pstack" / name] = content

    # Check every excerpt against this pin before changing a working installation.
    controller = pstack.controller()
    for name, path in pstack.methods().items():
        if not pstack.read(path):
            raise ValueError(f"pstack 方法没有可用内容 {name}")
    replacements = {"install.py": ROOT / "install.py", "scripts/guide.py": skill / "scripts/guide.py",
                    "scripts/next_work.py": skill / "scripts/next_work.py"}
    for pattern in ["SKILL.md", "references/*.md", "scripts/*.py"]:
        for source in SOURCE.glob(pattern):
            content = source.read_text(encoding="utf-8")
            if source == SOURCE / "SKILL.md":
                content = content.replace("<!-- pstack:controller -->", controller)
            if source.suffix == ".md":
                for short, target in replacements.items():
                    content = content.replace("python3 -B " + short, command(target))
            files[skill / source.relative_to(SOURCE)] = content.encode()
    files[rules] = text
    retired = skill / "scripts/sync.py"
    if retired.is_file() and b"Exchange only immutable experience files" in retired.read_bytes():
        files[retired] = None
    # Remove only the unchanged V9 instructions superseded by upstream playbooks.
    for name, sha in {
        "change": "8230f4a5addbcea8711bcf25de778eeb3b613f76",
        "resume": "be4837f76075a2ca9f30d1e164dacf44465cacef",
        "understand": "b218a578570370765eba0751ea6ac4ce077a34cb",
    }.items():
        old = skill / f"references/{name}.md"
        if old.is_file() and upstream.blob_sha(old.read_bytes()) == sha:
            files[old] = None

    backup = data / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    changed = 0
    for target, content in files.items():
        if target.exists():
            if target.read_bytes() == content:
                continue
            saved = backup / (target.name if target.parent == codex else target.relative_to(home))
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, saved)
        if content is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        changed += 1
    print(f"ZStack 已就绪，写入 {changed} 个文件。\n技能 {skill}\n规则 {rules}\n本机数据 {data}")
    if backup.exists():
        print(f"旧文件备份 {backup}")
    if use_hooks and codex / "hooks.json" in files:
        print("请在 Codex /hooks 中审核并信任 ZStack 的事件处理器。未信任时仍可使用技能和本机案例。")
    if not offline:
        upstream.notice(data, installing=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--update", action="store_true", help="快进拉取 ZStack 并用新版本安装")
    mode.add_argument("--check", action="store_true", help="只读比较 pstack 及当前原件")
    mode.add_argument("--accept", metavar="COMMIT", help="采纳已复核的 pstack 完整提交到仓库")
    parser.add_argument("--include", action="append", default=[], metavar="PATH", help="额外评估或纳入指定方法")
    parser.add_argument("--project", action="append", default=[], metavar="NAME=PATH", help="绑定本机项目")
    parser.add_argument("--offline", action="store_true", help="只安装本地文件")
    parser.add_argument("--hooks", action=argparse.BooleanOptionalAction, help="注册或移除本机 ZStack 事件处理器")
    args = parser.parse_args()
    offline = args.offline or os.getenv("ZSTACK_OFFLINE") == "1"
    if offline and (args.update or args.check or args.accept is not None):
        parser.error("离线模式不执行联网命令")
    if args.check or args.accept is not None:
        if args.accept is not None and not re.fullmatch("[0-9a-f]{40}", args.accept):
            parser.error("请使用 --check 显示的完整提交 SHA")
        _, home = locations()
        cases = list(experiences.visible(home / "zstack", Path.cwd().resolve()))
        upstream.review(DATA / "pstack", args.accept, args.include, cases)
    elif args.include:
        parser.error("--include 需配合 --check 或 --accept 使用")
    elif args.update:
        subprocess.run(["git", "pull", "--ff-only"], cwd=ROOT, check=True)
        flags = [flag for flag in sys.argv[1:] if flag != "--update"]
        subprocess.run([sys.executable, "-B", str(ROOT / "install.py"), *flags], check=True)
    else:
        install(args.project, offline, args.hooks)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"ZStack 操作未完成，请检查 {exc}")
