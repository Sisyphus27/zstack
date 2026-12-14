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
    "reframe": "借用相关领域的术语重新表述问题",
    "interrogate": "质疑方案并用实测核实问题",
    "in-your-own-words": "用自己的话复述用户的目标和问题",
    "ketchup": "用白话汇报进展和待决事项，不做修改",
    "bro": "把上一条回答讲得更简单，保留关键事实、限制和不确定性",
    "automate-me": "把个人工作习惯整理成技能",
    "arena": "用多路独立候选方案盲打、跨模型裁判与嫁接，选出最强开局或破局方案",
    "create-verification-skill": "为项目创建验证技能",
    "maintain-verification-skill": "核查并更新项目的验证技能",
}


SHORTCUT_DESCRIPTIONS = {
    "reflect": "用户点名时执行（或同类错 ≥ 2 次由主控提议并获批后执行）：复盘本次对话，提炼可复用的经验。",
    "correct": "用户点名时执行（或同类错 ≥ 2 次由主控提议并获批后执行）：找出反复出现的错误并阻止复发。",
}

SHORTCUT_OVERRIDES = {
    "reflect": """
## 本机覆写（T3 Code / 接续会话 / 单一真源）
1. **接续会话溯源**：若当前为交接或压缩恢复线程，先查交接记录引用的前序 T3 线程 ID（及用户点名的关联线程），用 `t3_thread_read` 补读真实纠正、报错与漏检，并对照项目进度记录与审计报告；不跨项目遍历无关私聊。
2. **分层落盘路由**：项目专属改进留项目内（优先脚本/测试，其次项目规则）；跨项目通用底座改动回流 `zstack` 源码仓并用 `install.py` 同步，绝不写 `.cursor/skills/`，不改 `<PSTACK_DIR>` 或 ARIS 上游源码，不单改部署副本。
3. **先批后改**：按 `Accepted（问题 / 提案 / 目标路径）/ Rejected（原因）/ Backlog` 汇报，获批后再改。
""",
    "correct": """
## 本机覆写（T3 Code / 科研与工程仓库）
1. **取证范围**：除 `git log`、review 意见与代码注释外，一并核查当前及交接前序 T3 线程（`t3_thread_read`）纠偏、项目进度/审计记录与失败日志，确认同类错误真实发生至少两次。
2. **先提方案、禁擅自提交**：按“架构消除 → 类型/校验脚本/钩子 → 行为测试 → 最后才写规则”汇报错误类、证据与最小方案，获批再动手；跳过上游自动 `one commit each`、开分支与开 PR。
3. **防规则膨胀**：能用脚本或测试封死的绝不堆散文，不往 `AGENTS.md` 硬加冗余对照表。
""",
    "automate-me": """
## 本机覆写（T3 Code / 双端 z-mode）
1. **默认目标**：本机个人模式默认指向 `z-mode`（源码在 `zstack` 仓库，部署在双端技能目录），不查找或写入 `.cursor/skills/*-mode/`；重复运行优先增量修订。
2. **替代 `agent-transcripts/`**：仅在授权范围内结合当前线程、交接链路或用户点名的近期 T3 线程（`t3_thread_read`）与既有记录，仅沉淀真实出现至少 2 次的习惯，不跨项目遍历无关私聊。
3. **替代 `create-skill` 与发布流**：本机无 `create-skill`，改读 `<PSTACK_DIR>/skills/poteto-mode/playbooks/authoring-a-skill.md` 并配合 `<PSTACK_DIR>/skills/unslop/SKILL.md` 精简；草案获批后优先回流 `zstack` 并用 `install.py` 同步，跳过上游 `worktree`、自动提交与开 PR。
""",
    "arena": """
## 本机覆写（T3 Code / 科研多解竞技）
1. **适用边界**：用于高杠杆、难逆转的开局定型（立题主线、算法/系统架构、论文故事线或章节大纲）及「思路/方向卡住」破局（先挑破旧前提再竞技）；**不用于**查 bug 根因、数据异常排障或已有明确路径的常规执行。
2. **统一模型池与裁判**：本机无 `~/.cursor/rules/pstack-models.mdc` 及 Cursor 专属模型名；所有并行候选与独立只读盲评裁判统一默认走 `codex / gpt-6.3-astra`（非用户显式点名不派发 `gemini-4-neon` 或 `gpt-6.2-sol` 子代理）。若当前会话由 Neon 主控，由主控本人在 Phase D/E 承担跨家族复核与嫁接；纯 Codex 入口无 Neon 主控时如实披露同族独立审查。
3. **隔离目录与派发方式**：T3 下跨模型候选走 `delegate_task` 异步并行（同平台才用原生 subagent）；严禁建 linked git worktree 或硬写 `/tmp/`，改用 `isolation: "shared"` + 各自不重叠的独立草稿目录（如会话 scratch 或 `arena-<slug>/candidate-1..N/`），不改动业务代码与分支。
""",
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
    for name in changed:
        print(name, blobs[name], "→", remote[name])
    if not accept:
        print(f"已选范围有 {len(changed)} 处变化")
        return

    updates = {VENDOR / name: download(name, remote[name]) for name in changed}
    meta = ".cursor-plugin/plugin.json"
    version = json.loads(download(meta, remote[meta]))["version"]
    pin.update(commit=commit, tree=folder, version=version, blobs={n: remote[n] for n in blobs})
    updates[VENDOR / "source.json"] = encode(pin)
    write_files(updates, dry_run)


def rules(path, skill):
    text = path.read_bytes().decode() if path.exists() else ""
    link = (skill / "SKILL.md").as_posix()
    line = (f"- **z-mode。** 科研与工程主控开场默认读取并遵循 [z-mode](<{link}>)；"
            "T3 聊天禁原生 LaTeX（改用 Unicode 算式或代码块），不用内部代码代号作主语。"
            "简单问答、单查进度和明确小改直接处理。被委派者仅按任务书点名加载。")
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


def shortcut(name, target):
    desc = SHORTCUT_DESCRIPTIONS.get(name, f"仅在用户点名时，{SHORTCUTS[name]}。")
    override = SHORTCUT_OVERRIDES.get(name, "").replace("<PSTACK_DIR>", target.as_posix())
    return f"""---
name: {name}
description: {desc}
disable-model-invocation: true
---
{SHORTCUT_MARKER}

先读 [平台映射](../z-mode/harness-t3.md)。
再完整读取 `{target.as_posix()}/skills/{name}/SKILL.md`。
相对引用从原件目录解析。提交、推送、委派与修改仍受当前授权和项目规则约束。
{override}""".encode()


def install(home, originals, dry_run):
    missing = {f"skills/{name}/SKILL.md" for name in SHORTCUTS} - originals.keys()
    if missing:
        raise ValueError(f"清单缺少手动技能原件 {sorted(missing)}")
    codex, gemini = home / ".codex", home / ".gemini"
    target = home / ".pstack"
    files = {target / name: data for name, data in originals.items()}
    clients = [(codex / "skills", codex / "AGENTS.md"),
               (gemini / "config/skills", gemini / "GEMINI.md")]
    for skills, path in clients:
        skill = skills / "z-mode"
        for name in ("SKILL.md", "harness-t3.md"):
            source = (SKILL / name).read_bytes()
            files[skill / name] = source.replace(b"<PSTACK_DIR>", target.as_posix().encode())
        files[path] = rules(path, skill)
        for name in SHORTCUTS:
            entry = skills / name / "SKILL.md"
            if entry.exists() and SHORTCUT_MARKER.encode() not in entry.read_bytes():
                print("跳过同名外部技能", entry)
                continue
            files[entry] = shortcut(name, target)
            if skills == codex / "skills":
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
