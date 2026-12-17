"""Deploy z-mode offline or compare the selected pstack files with GitHub."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor/pstack"
SKILL = ROOT / "skills/z-mode"
SHORTCUT_MARKER = "<!-- z-mode:shortcut -->"
SHORTCUTS = {
    "reflect": "复盘本次对话，提炼可复用的经验",
    "correct": "找出反复出现的错误并阻止复发",
    "no-prose": "把可自动检查的文字规则改成代码或测试",
    "sharpen": "在原范围内细化任务要求",
    "reframe": "借相关领域的概念重述问题，完整流程含术语梳理和外链核验",
    "interrogate": "质疑方案并用实测核实问题",
    "in-your-own-words": "用自己的话复述用户的目标和问题",
    "ketchup": "用白话汇报进展和待决事项，不做修改",
    "bro": "把上一条回答讲得更简单，保留关键事实、限制和不确定性",
    "automate-me": "把个人工作习惯整理成技能",
    "arena": "用多路独立候选方案盲打、跨模型裁判与嫁接，选出最强开局或破局方案",
    "create-verification-skill": "为项目创建验证技能",
    "maintain-verification-skill": "核查并更新项目的验证技能",
}


SHORTCUT_ANCHORS = {
    "reflect": "learning", "correct": "learning", "no-prose": "learning",
    "arena": "arena", "automate-me": "automate-me",
    "interrogate": "interrogate",
    "create-verification-skill": "verification",
    "maintain-verification-skill": "verification",
}


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def verified(name, content, sha):
    if hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest() != sha:
        raise ValueError(f"Git blob SHA1 不符 {name}")
    return content


def local_files():
    manifest = (VENDOR / "source.json").read_bytes()
    pin = json.loads(manifest)
    names = {p.relative_to(VENDOR).as_posix() for p in VENDOR.rglob("*") if p.is_file()}
    diff = names ^ (pin["blobs"].keys() | {"source.json"})
    if diff:
        raise ValueError(f"原件目录与清单不符 {sorted(diff)}")
    files = {name: verified(name, (VENDOR / name).read_bytes(), sha)
             for name, sha in pin["blobs"].items()}
    print(f"pstack {pin['version']} {pin['commit']}  {len(files)} 份原件校验通过")
    return pin, {**files, "source.json": manifest}


def write_files(files, dry_run):
    changed = 0
    for path, content in files.items():
        if path.is_file() and path.read_bytes() == content:
            continue
        changed += 1
        if dry_run:
            print("写入", path)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)  # Update in place to preserve GEMINI.md hard links.
    print("预览" if dry_run else "写入", changed, "个文件")


def api(path):
    endpoint = "repos/cursor/plugins/git/" + path
    if shutil.which("gh"):
        cmd = ["gh", "api", "--hostname", "github.com", endpoint]
        result = subprocess.run(cmd, capture_output=True, timeout=30)
        if not result.returncode:
            return json.loads(result.stdout)
    with urlopen("https://api.github.com/" + endpoint, timeout=30) as r:
        return json.load(r)


def tree(ref):
    result = api("trees/" + ref)
    if result["truncated"]:
        raise ValueError("GitHub 目录清单不完整")
    return {entry["path"]: entry["sha"] for entry in result["tree"]}


def download(name, sha):
    data = base64.b64decode(api("blobs/" + sha)["content"])
    return verified(name, data, sha)


# Review new host assumptions on upgrade only. A mention is not a runtime requirement.
PLATFORM_TERMS = re.compile(
    r"\.cursor/[\w./-]+|/loop\b|Cursor [A-Z][\w-]+|environment:\s*[\"']?cloud\b[\"']?|"
    r"\b(?:Task|AskQuestion|todolist|generalPurpose|poteto-agent|agent-transcripts|"
    r"cloud_base_branch|run_in_background|subagent_type|file_attachments|pstack-models\.mdc|Bugbot|"
    r"worktree|(?:claude|grok|gemini|gpt)-[\w.-]+)\b"
)


def upstream(pin, accept, dry_run):
    commit = accept or api("ref/heads/main")["object"]["sha"]
    root = api("commits/" + commit)["tree"]["sha"]
    folder = tree(root)["pstack"]
    remote = tree(folder + "?recursive=1")
    print("上游提交", commit, "pstack", folder)
    blobs = pin["blobs"]
    missing = blobs.keys() - remote.keys()
    if missing:
        raise ValueError(f"已选文件被移除或改名，保留原版 {sorted(missing)}")
    changed = [name for name, sha in blobs.items() if remote[name] != sha]
    updates = {}
    for name in changed:
        print(name, blobs[name], "→", remote[name])
        if not accept and not name.endswith(".md"):
            continue
        path = VENDOR / name
        updates[path] = download(name, remote[name])
        if name.endswith(".md"):
            old = set(PLATFORM_TERMS.findall(path.read_text(encoding="utf-8")))
            added = set(PLATFORM_TERMS.findall(updates[path].decode())) - old
            if added:
                print("请复核新增平台引用", name, ", ".join(sorted(added)))
    if not accept:
        print(f"已选范围有 {len(changed)} 处变化")
        return

    meta = ".cursor-plugin/plugin.json"
    version = json.loads(download(meta, remote[meta]))["version"]
    pin.update(commit=commit, tree=folder, version=version, blobs={n: remote[n] for n in blobs})
    updates[VENDOR / "source.json"] = encode(pin)
    write_files(updates, dry_run)


def rules(path, skill):
    text = path.read_bytes().decode() if path.exists() else ""
    link = (skill / "SKILL.md").as_posix()
    line = (f"- **z-mode。** 复杂任务、接续、纠偏、方向质疑、判断能否交付或用户要求专项流程时，主控按目标读取并遵循 [z-mode](<{link}>)，无需用户点名。"
            "T3 聊天禁原生 LaTeX（改用 Unicode 算式或代码块），不用内部代码代号作主语。"
            "单查数值、普通进度和明确小改直接处理。被委派者仅按任务书点名加载。")
    marker = re.compile(r"(?m)^- \*\*(?:ZStack|z-mode)。\*\*[^\r\n]*")
    if marker.search(text):
        return marker.sub(lambda _: line, text, count=1).encode()
    newline = "\r\n" if "\r\n" in text else "\n"
    section = re.search(r"(?m)^## 工作范围与授权\r?\n(?:\r?\n)?", text)
    if section:
        pos = section.end()
        return (text[:pos] + line + newline + text[pos:]).encode()
    heading = re.search(r"(?m)^# [^\r\n]+\r?\n(?:\r?\n)?", text)
    if heading:
        pos = heading.end()
        return (text[:pos] + line + newline + text[pos:]).encode()
    if text and not text.endswith("\n"):
        text += newline
    return (text + line + newline).encode()


def clean_hooks(raw):
    config = json.loads(raw)
    hooks = config.get("hooks", {})
    marker = re.compile(r"""(?<!\S)['"]?--zstack-v7['"]?(?!\S)""")
    for event, groups in list(hooks.items()):
        for group in list(groups):
            handlers = group.get("hooks", [])
            others = [h for h in handlers if not marker.search(h.get("command", ""))]
            if len(others) == len(handlers):
                continue
            if others:
                group["hooks"] = others
            else:
                groups.remove(group)
                if not groups:
                    del hooks[event]
    return raw if config == json.loads(raw) else encode(config)


def shortcut(name, target, *, codex):
    anchor = SHORTCUT_ANCHORS.get(name)
    section = f"#{anchor}" if anchor else ""
    # T3's Antigravity provider filters its startup list using this field.
    # Codex uses agents/openai.yaml instead.
    policy = "" if codex else "disable-model-invocation: true\n"
    return f"""---
name: {name}
description: {SHORTCUTS[name]}。只在用户明确要求该操作时使用。
{policy}---
{SHORTCUT_MARKER}

先按[本次交付范围](../z-mode/SKILL.md#执行)确定要做的部分，再读[平台映射](../z-mode/harness-t3.md{section})。
完整读取 `{target.as_posix()}/skills/{name}/SKILL.md`，按上述范围使用。
相对引用从原件目录解析。提交、推送、委派与修改仍受当前授权和项目规则约束。
""".encode()


def check_routes(sources, originals):
    """Check explicit pstack paths and local links, including the generated shortcuts."""
    required = {f"skills/{name}/SKILL.md" for name in SHORTCUTS}
    links = {("SKILL.md", "执行")}
    links.update(("harness-t3.md", anchor) for anchor in SHORTCUT_ANCHORS.values())
    headings = set()
    for name, data in sources.items():
        if not name.endswith(".md"):
            continue
        text = data.decode()
        required.update(re.findall(r"`(?:<PSTACK_DIR>/)?(skills/[\w./-]+\.md)`", text))
        for target, anchor in re.findall(r"\]\(([\w.-]+\.md)?(?:#([\w-]+))?\)", text):
            links.add((target or name, anchor))
        for title in re.findall(r"^## (.+)$", text, re.MULTILINE):
            headings.add((name, title.strip().lower().replace(" ", "-")))
    missing = required - originals.keys()
    if missing:
        raise ValueError(f"清单缺少入口引用的 pstack 原件 {sorted(missing)}")
    for name, anchor in sorted(links):
        if name not in sources or (anchor and (name, anchor) not in headings):
            raise ValueError(f"缺少入口 {name}#{anchor}")


def install(home, originals, dry_run):
    sources = {name: (SKILL / name).read_bytes()
               for name in ("SKILL.md", "harness-t3.md", "aris.md", "aris_check.py")}
    check_routes(sources, originals)
    codex, gemini = home / ".codex", home / ".gemini"
    target = home / ".pstack"
    files = {target / name: data for name, data in originals.items()}
    clients = [(codex / "skills", codex / "AGENTS.md"),
               (gemini / "config/skills", gemini / "GEMINI.md")]
    for skills, path in clients:
        skill = skills / "z-mode"
        is_codex = skills == codex / "skills"
        for name, source in sources.items():
            files[skill / name] = (source.replace(b"<PSTACK_DIR>", target.as_posix().encode())
                                   .replace(b"<ZMODE_DIR>", skill.as_posix().encode()))
        files[path] = rules(path, skill)
        for name in SHORTCUTS:
            entry = skills / name / "SKILL.md"
            if entry.exists() and SHORTCUT_MARKER.encode() not in entry.read_bytes():
                print("跳过同名外部技能", entry)
                continue
            files[entry] = shortcut(name, target, codex=is_codex)
            if is_codex:
                files[entry.parent / "agents/openai.yaml"] = b"policy:\n  allow_implicit_invocation: false\n"
    hooks = codex / "hooks.json"
    if hooks.exists():
        files[hooks] = clean_hooks(hooks.read_bytes())

    data, archive = codex / "zstack", codex / "zstack-v11-archive"
    if data.exists() and archive.exists():
        raise FileExistsError(f"已有归档，未覆盖 {archive}")
    write_files(files, dry_run)
    if data.exists():
        print("归档", data, "→", archive)
        if not dry_run:
            data.rename(archive)
    legacy = [skills / "zstack" for skills, _ in clients]
    # V11 used ~/.agents on fresh Codex installations.
    fallback = home / ".agents/skills/zstack"
    if (fallback / "scripts/guide.py").is_file():
        legacy.append(fallback)
    for old in legacy:
        if not (old.exists() or old.is_symlink()):
            continue
        print("移除", old)
        if dry_run:
            continue
        if old.is_symlink():
            old.unlink()
        else:
            shutil.rmtree(old)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home(), help="指定安装用的用户根目录")
    parser.add_argument("--dry-run", action="store_true", help="只列出待改动路径")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="只读比较上游 main")
    mode.add_argument("--accept", metavar="COMMIT", help="仅将上游完整提交同步到 vendor/pstack")
    args = parser.parse_args()
    if args.accept is not None and not re.fullmatch("[0-9a-f]{40}", args.accept):
        parser.error("--accept 需要完整的 40 位 Git 提交 SHA")
    pin, files = local_files()
    if args.check or args.accept:
        upstream(pin, args.accept, args.dry_run)
    else:
        install(args.home.expanduser().resolve(), files, args.dry_run)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"未完成，请检查 {exc}")
