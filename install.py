"""Deploy z-mode offline or compare the selected pstack files with GitHub."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import sys
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor/pstack"
SKILL = ROOT / "skills/z-mode"
SHORTCUT_MARKER = "<!-- z-mode:shortcut -->"
RETIRED_SKILLS = ("codex-orchestration", "architecture-checkpoint", "research-dialogue")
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


def blob_id(content):
    return hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()


def verified(name, content, sha):
    if blob_id(content) != sha:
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


def upstream(pin, originals, sources, accept, dry_run):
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
        updates[name] = download(name, remote[name])
        if name.endswith(".md"):
            old = set(PLATFORM_TERMS.findall(originals[name].decode()))
            added = set(PLATFORM_TERMS.findall(updates[name].decode())) - old
            if added:
                print("请复核新增平台引用", name, ", ".join(sorted(added)))
    check_routes(sources, {**originals, **updates})
    if not accept:
        print(f"已选范围有 {len(changed)} 处变化")
        return

    meta = ".cursor-plugin/plugin.json"
    version = json.loads(download(meta, remote[meta]))["version"]
    candidate = dict(pin, commit=commit, tree=folder, version=version, blobs={n: remote[n] for n in blobs})
    updates["source.json"] = (json.dumps(candidate, ensure_ascii=False, indent=2) + "\n").encode()
    write_files({VENDOR / name: data for name, data in updates.items()}, dry_run)


def rules(path, skill, target):
    text = path.read_bytes().decode() if path.exists() else ""
    link = (skill / "SKILL.md").as_posix()
    line = (f"- **z-mode。** 复杂目标、端到端交付、接续、纠偏、方向质疑或交付判断，主控主动读 [z-mode](<{link}>) 并执行，按剧本派发可独立验收的工作。"
            f"用户点名 $name 或 /name 时直读 `{target.as_posix()}/skills/<name>/SKILL.md` 及同级 z-mode 覆写。"
            "单查数值、进度和明确小改直接办，单问原因、开放讨论或架构复盘只读。被委派者只按任务书加载。默认中文，T3 聊天禁原生 LaTeX，用 Unicode 算式或代码块。")
    marker = re.compile(r"(?m)^(\ufeff?)- \*\*(?:ZStack|z-mode)。\*\*[^\r\n]*")
    updated, count = marker.subn(lambda match: match[1] + line, text)
    if count > 1:
        raise ValueError(f"重复的 z-mode 入口 {path}")
    if count:
        return updated.encode()
    newline = "\r\n" if "\r\n" in text else "\n"
    section = re.search(r"(?m)^## 工作范围与授权\r?\n(?:\r?\n)?", text)
    heading = section or re.search(r"(?m)^# [^\r\n]+\r?\n(?:\r?\n)?", text)
    if heading:
        pos = heading.end()
        return (text[:pos] + line + newline + text[pos:]).encode()
    if text and not text.endswith("\n"):
        text += newline
    return (text + line + newline).encode()


def shortcut(name, target, *, codex):
    # T3's Antigravity provider filters its startup list using this field.
    # Codex uses agents/openai.yaml instead.
    policy = "" if codex else "disable-model-invocation: true\n"
    return f"""---
name: {name}
description: {SHORTCUTS[name]}。只在用户明确要求该操作时使用。
{policy}---
{SHORTCUT_MARKER}

先读[宿主映射](../z-mode/harness-t3.md)和[本地覆写](../z-mode/overlay.md)。
完整读取 `{target.as_posix()}/skills/{name}/SKILL.md`，只执行本次请求所需部分。
""".encode()


def slug(title):
    return re.sub("[^a-z0-9 -]", "", title.lower()).replace(" ", "-")


def check_routes(sources, originals):
    """Require a local destination for each route before deploying or accepting an upgrade."""
    docs = {name: data.decode() for name, data in sources.items() if name.endswith(".md")}
    entry, host, overlay = (docs[name] for name in ("SKILL.md", "harness-t3.md", "overlay.md"))
    for name in ("SKILL.md", "overlay.md", "harness-t3.md"):
        for term in ("先前诊断", "freshContext=false", "连续闭环", "0 次 Codex 派发", "0 Codex 派发", "置顶契约"):
            if term in docs[name]:
                raise ValueError(f"{name} 禁用旧编排规则「{term}」")
    root = "skills/poteto-mode"
    mode = originals[f"{root}/SKILL.md"].decode()
    worker = originals[f"{root}/worker.md"].decode().splitlines()
    if (f"<PSTACK_DIR>/{root}/SKILL.md" not in entry or "(harness-t3.md)" not in entry
            or "(overlay.md)" not in entry or "(aris.md)" not in overlay):
        raise ValueError("主控入口须链接 poteto-mode/SKILL.md、harness-t3.md、overlay.md、aris.md")
    delegation = host.partition("\n## Delegation\n")[2].partition("\n## ")[0]
    kickoff = delegation.partition("```text\n")[2].partition("\n```")[0].splitlines()
    if (len(worker) != 11 or not worker[6].startswith("- Never call") or not worker[7].startswith("- Open every PR")
            or len(kickoff) < 5 or kickoff[0] != f"Read <PSTACK_DIR>/{root}/worker.md before anything else."
            or "z-mode/worker.md" in "\n".join(kickoff)
            or "<CODEX_ZMODE_DIR>/overlay.md" not in kickoff[1] or "<CODEX_ZMODE_DIR>/harness-t3.md" not in kickoff[1]
            or "<GEMINI_ZMODE_DIR>/overlay.md" not in kickoff[1] or "<GEMINI_ZMODE_DIR>/harness-t3.md" not in kickoff[1]
            or "worker.md 第 7–11 行" not in overlay
            or not kickoff[-3].startswith("PERSIST ") or not kickoff[-2].startswith("STOP-WHEN ")
            or not kickoff[-1].startswith("STOP ")):
        raise ValueError("请复核 worker.md、目标端路径、三栏停机线与 overlay.md 的覆写范围")
    finish = host.partition("\n## Local finish\n")[2].partition("\n## ")[0]
    research = overlay.partition("\n## 科研对照\n")[2].partition("\n## ")[0]
    question = ("待检验命题", "实际干预", "会改变选择的结果")
    findings = "交付最窄可支持结论、反例与未隔离因素"
    followup = ("指标口径", "判别性下一步")
    for location, body, required in (
        ("SKILL.md 执行", entry.partition("## 执行")[2], ("现役", "主线程禁", "目录迁移", "多文件改动", "点名", "等其返回")),
        ("overlay.md 执行者", overlay, ("默认冷启全新执行者", "局部探针失败只停该探针", "可达路径", "禁留兼容壳",
                                     "产消读写分离")),
        ("harness-t3.md 路由", host, ("Antigravity 主控", "gpt-6.2-sol", "gpt-6.3-astra",
                                  'serviceTier: "default"', 'serviceTier: "priority"', 'serviceTier: "ultrafast"')),
        ("harness-t3.md 目标端", kickoff[1], ("Antigravity",)),
        ("harness-t3.md 检查表", host.splitlines(), ("## 强制检查",)),
        ("harness-t3.md Delegation", "\n".join(kickoff[2:-3]), question),
        ("harness-t3.md STOP-WHEN", kickoff[-2], (findings, "验收证据", "仅完成回放、核账或制表不足以收口")),
        ("harness-t3.md Local finish", finish, ("全部必需输出", "建议新开会话接续",
                                               "最终主张不得超出执行证据的归因边界", "保留反例", *followup)),
        ("overlay.md 科研对照", research, (*question, "核对原始输出与结构化事实摘要", findings, *followup,
                                       "主控不得越出执行证据升级归因或省略反例")),
    ):
        for term in required:
            if term not in body:
                raise ValueError(f"{location} 缺少契约要求「{term}」")
    headings = {name: set(map(slug, re.findall(r"^## (.+)$", doc, re.M))) for name, doc in docs.items()}
    for name, doc in docs.items():
        for file, anchor in re.findall(r"\]\(([\w.-]+\.md)?(?:#([\w-]+))?\)", doc):
            dest = file or name
            if dest not in docs or (anchor and anchor not in headings[dest]):
                raise ValueError(f"缺少入口 {dest}#{anchor}")

    index = mode.partition("\n## Playbooks\n")[2].strip().split("\n\n")[-1]
    titles = [slug(t) for t in index.split(", ")]
    skip = re.findall(r"`([\w-]+)`", host.partition("| 跳过剧本 |")[2].split("\n")[0])
    books = {Path(p).stem: data.decode() for p, data in originals.items()
             if p.startswith(f"{root}/playbooks/") and p.endswith(".md")}
    routes = set(books) | set(skip) | {"opening-a-pr"}
    if (len(titles), len(books), len(skip), len(routes)) != (22, 15, 6, 22) or set(titles) != routes:
        raise ValueError(f"剧本索引与本机落点不符 {sorted(set(titles) ^ routes)}")
    calls = [body.count("Run **Opening a PR**") for body in books.values()]
    mapping = re.findall(r"^\| `Opening a PR` \| \[[^]]+\]\(#local-finish\) \|$", host, re.M)
    if calls.count(1) != 7 or sum(body.count("**Opening a PR**") for body in books.values()) != 7 or len(mapping) != 1:
        raise ValueError("请复核 Opening a PR 的七处调用及 #local-finish 映射")

    principles = mode.partition("\n## Principles\n")[2].partition("\n## ")[0]
    leaves = re.findall(r"^- \*\*([^*]+)\*\*(?: \(\*\*(principle-[\w-]+)\*\*\))?", principles, re.M)
    paths = {f"skills/{alias or 'principle-' + slug(title)}/SKILL.md" for title, alias in leaves}
    actual = {p for p in originals if p.startswith("skills/principle-") and p.endswith("/SKILL.md")}
    if len(leaves) != 24 or len(paths) != 24 or paths != actual:
        raise ValueError(f"24 条原则与原件不符 {sorted(paths ^ actual)}")
    if "`typescript-best-practices`" not in host or "verify-*/SKILL.md" not in host:
        raise ValueError("缺少 typescript-best-practices 或项目验收映射")
    required = {"LICENSE"} | {f"skills/{name}/SKILL.md" for name in SHORTCUTS}
    for doc in docs.values():
        required.update(re.findall(r"<PSTACK_DIR>/(skills/[\w./-]+\.md)", doc))
    for path, data in originals.items():
        if not path.endswith(".md"):
            continue
        doc = data.decode()
        for link in re.findall(r"\]\(((?:\.\.?/|references/)[\w./-]+)\)", doc):
            target = link + "README.md" if link.endswith("/") else link
            required.add(posixpath.normpath(posixpath.join(posixpath.dirname(path), target)))
        for book in re.findall(r"`playbooks/([\w-]+)\.md`", doc):
            if book not in skip:
                required.add(f"{root}/playbooks/{book}.md")
    if required - originals.keys():
        raise ValueError(f"缺少引用的 pstack 原件 {sorted(required - originals.keys())}")
    if len(originals.keys() - {"source.json"}) != 73:
        raise ValueError("请核对 73 份 pstack 原件的范围")


def is_link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def remove_link(path):
    if path.is_symlink():
        path.unlink()
    else:
        os.rmdir(path)  # Windows directory junction, never recurse into its target.


def retire_skills(skills, dry_run):
    for name in RETIRED_SKILLS:
        entry = skills / name
        linked = is_link(entry)
        if not linked and not entry.is_dir():
            continue
        print("计划移除" if dry_run else "移除", entry)
        if not dry_run:
            if linked:
                remove_link(entry)
            else:
                shutil.rmtree(entry)


def backup(path):
    dest = path.with_name(path.name + ".bak")
    index = 0
    while os.path.lexists(dest):
        index += 1
        dest = path.with_name(f"{path.name}.bak.{index}")
    path.rename(dest)


def link_directory(path, target):
    try:
        path.symlink_to(target, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        subprocess.run(["cmd", "/c", "mklink", "/J", str(path), str(target)],
                       check=True, capture_output=True)


def repair_providers(home, gemini, dry_run):
    providers = home / ".t3/userdata/providers/antigravity"
    if not providers.is_dir():
        return
    for provider in providers.iterdir():
        if not provider.is_dir():
            continue
        for name in ("GEMINI.md", "config/skills"):
            path, target = provider / name, gemini / name
            if path.exists() and target.exists() and path.samefile(target):
                continue
            print("计划链接" if dry_run else "链接", path, "->", target)
            if dry_run:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            if is_link(path):
                remove_link(path)
            elif path.exists():
                if name == "config/skills" and path.is_dir():
                    for skill in path.iterdir():
                        dest = target / skill.name
                        if (skill.name not in RETIRED_SKILLS and skill.is_dir()
                                and not os.path.lexists(dest)):
                            shutil.copytree(skill, dest)
                    backup(path)
                elif name == "GEMINI.md" and path.is_file() and path.read_bytes() == target.read_bytes():
                    path.unlink()
                else:
                    backup(path)
            if name == "config/skills":
                link_directory(path, target)
            elif os.name == "nt":
                try:
                    os.link(target, path)
                except OSError:
                    path.symlink_to(target)
            else:
                path.symlink_to(target)
            if not path.exists() or not path.samefile(target):
                raise ValueError(f"链接不同源 {path} -> {target}")


def install(home, originals, sources, dry_run):
    codex, gemini = home / ".codex", home / ".gemini"
    target = home / ".pstack"
    files = {target / name: data for name, data in originals.items()}
    codex_zmode = (codex / "skills/z-mode").as_posix().encode()
    gemini_zmode = (gemini / "config/skills/z-mode").as_posix().encode()
    clients = [(codex / "skills", codex / "AGENTS.md"),
               (gemini / "config/skills", gemini / "GEMINI.md")]
    for skills, path in clients:
        skill = skills / "z-mode"
        is_codex = skills == codex / "skills"
        for name, source in sources.items():
            files[skill / name] = (source.replace(b"<PSTACK_DIR>", target.as_posix().encode())
                                   .replace(b"<CODEX_ZMODE_DIR>", codex_zmode)
                                   .replace(b"<GEMINI_ZMODE_DIR>", gemini_zmode)
                                   .replace(b"<ZMODE_DIR>", skill.as_posix().encode()))
        files[path] = rules(path, skill, target)
        for name in SHORTCUTS:
            entry = skills / name / "SKILL.md"
            if entry.exists() and SHORTCUT_MARKER.encode() not in entry.read_bytes():
                print("跳过同名外部技能", entry)
                continue
            files[entry] = shortcut(name, target, codex=is_codex)
            if is_codex:
                files[entry.parent / "agents/openai.yaml"] = b"policy:\n  allow_implicit_invocation: false\n"
    old = target / "source.json"
    if old.is_file():
        previous = json.loads(old.read_bytes())["blobs"]
        for name in sorted(previous.keys() - originals.keys()):
            path = target / name
            if not name.startswith("skills/") or not path.is_relative_to(target) or path.resolve() != path:
                continue
            if not path.is_file():
                continue
            if blob_id(path.read_bytes()) != previous[name]:
                print("保留本地改动", path)
                continue
            print("计划移除" if dry_run else "移除", path)
            if not dry_run:
                path.unlink()
    write_files(files, dry_run)
    for skills, _ in clients:
        retire_skills(skills, dry_run)
    repair_providers(home, gemini, dry_run)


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
    sources = {name: (SKILL / name).read_bytes()
               for name in ("SKILL.md", "harness-t3.md", "overlay.md", "aris.md", "aris_check.py")}
    if args.check or args.accept:
        upstream(pin, files, sources, args.accept, args.dry_run)
    else:
        check_routes(sources, files)
        install(args.home.expanduser().resolve(), files, sources, args.dry_run)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"未完成，请检查 {exc}")
