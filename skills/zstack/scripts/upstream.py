"""Compare only cursor/plugins/pstack. Fetch documents as data, never run them."""
import base64
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from urllib.request import Request, urlopen


def api(path, timeout=20):
    endpoint = "repos/cursor/plugins/git/" + path
    if shutil.which("gh"):
        result = subprocess.run(
            ["gh", "api", "--hostname", "github.com", endpoint],
            capture_output=True, timeout=timeout, env={**os.environ, "GH_PROMPT_DISABLED": "1"})
        if not result.returncode:
            return json.loads(result.stdout)
    req = Request("https://api.github.com/" + endpoint, headers={"User-Agent": "zstack"})
    with urlopen(req, timeout=timeout) as response:
        return json.load(response)


def tree(ref, *, recursive=False, timeout=20):
    obj = api("trees/" + ref + ("?recursive=1" if recursive else ""), timeout)
    if obj["truncated"]:
        raise ValueError("GitHub 目录清单不完整，无法判断变化")
    return obj["sha"], {item["path"]: item["sha"] for item in obj["tree"]
                        if item["type"] == ("blob" if recursive else "tree")}


def snapshot(ref="main", timeout=20):
    commit, dirs = tree(ref, timeout=timeout)
    return commit, dirs["pstack"]


def notice(data, *, installing=False):
    """One top-level request on first ordinary use, at most once per day per pin."""
    if os.environ.get("ZSTACK_OFFLINE") == "1":
        return
    cache = data / "check.json"
    pin = json.loads((data / "pstack/source.json").read_text(encoding="utf-8"))
    try:
        if not installing and cache.exists() and time.time() - cache.stat().st_mtime < 86400:
            if json.loads(cache.read_bytes()).get("pin") == pin["tree"]:
                return
        commit, current = snapshot(timeout=10 if installing else 4)
        if current != pin["tree"]:
            print(f"\npstack 目录有变化（{commit[:10]}）。请用 install.py --check 查看影响，当前版本保持不变。")
        elif installing:
            print(f"pstack {pin['version']} 与上游目录一致。")
        state = {"pin": pin["tree"], "commit": commit, "tree": current}
    except (OSError, subprocess.SubprocessError, KeyError, ValueError) as exc:
        print(f"\npstack 检查未完成（{exc}），继续使用本地原件。")
        state = {"pin": pin["tree"], "failed": True}
    try:
        cache.write_text(json.dumps(state) + "\n", encoding="utf-8")
    except OSError:
        pass  # Read-only installations still work.


def blob_sha(content):
    header = f"blob {len(content)}\0".encode()
    return hashlib.sha1(header + content).hexdigest()


def verify(content, sha, name):
    if blob_sha(content) != sha:
        raise ValueError(f"原件内容与清单不一致，先核对 {name}")


def download(sha):
    data = base64.b64decode(api("blobs/" + sha)["content"])
    verify(data, sha, sha)
    return data


def method_name(path):
    return path.parent.name.removeprefix("principle-") if path.name == "SKILL.md" else path.stem


def impact(name, cases):
    skill = Path(__file__).resolve().parents[1]
    method = method_name(Path(name))
    docs = [skill / "SKILL.md", *sorted((skill / "references").glob("*.md"))]
    refs = [p.name for p in docs if ("`" + method + "`") in p.read_text(encoding="utf-8")]
    if method == "poteto-mode" or name.startswith("skills/principle-"):
        refs.append("主控入口")
    if "/playbooks/" in name or method == "figure-it-out":
        refs.append("任务执行和恢复")
    if method == "worker":
        refs.append("子代理交接")
    if method == "decision-log-template":
        refs.append("本机决策记录的列定义")
    if name.endswith("/SKILL.md") and not name.startswith(("skills/principle-", "skills/poteto-mode/")):
        refs.append("专项方法索引")
    refs.extend(c["id"] for c in cases if method in c.get("on", []) and not c.get("archived"))
    return "、".join(refs) or "未找到直接引用，按实际用途判断"


def review(folder, accepted=None, include=(), cases=()):
    path = folder / "source.json"
    pin = json.loads(path.read_text(encoding="utf-8"))
    selected = pin["blobs"]
    for name, sha in selected.items():
        verify((folder / name).read_bytes(), sha, name)
    commit, current = snapshot(accepted or "main")
    if accepted and commit != accepted:
        raise ValueError("确认的提交与返回的版本不一致")
    print(f"pstack {pin['version']}  {pin['commit'][:10]} → {commit}")
    additions = set(include) - selected.keys()
    if current == pin["tree"] and not additions:
        print(f"上游 pstack 目录没有变化。本地 {len(selected)} 份原件（含许可）校验通过。")
        return

    _, before = tree(pin["tree"], recursive=True)
    _, after = tree(current, recursive=True)
    version = json.loads(download(after[".cursor-plugin/plugin.json"]))["version"]
    print(f"目标版本 {version}  {pin['repo']}/tree/{commit}/pstack")
    changed = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
    if any(before.get(name) != sha for name, sha in selected.items()):
        raise ValueError("基线目录与本地清单不一致，请先核对来源")

    names = {method_name(Path(name)) for name in selected}
    names.update(p.stem for p in (Path(__file__).resolve().parents[1] / "references").glob("*.md"))
    for name in additions:
        if name not in after or not re.fullmatch(r"skills/[\w-]+/(SKILL\.md|playbooks/[\w-]+\.md)", name):
            raise ValueError(f"请选择上游清单中的技能或工作流原文 {name}")
        method = method_name(Path(name))
        if method in names or (folder / name).exists():
            raise ValueError(f"方法名或文件已存在，先处理冲突 {name}")
        names.add(method)

    updates = {}
    for name in sorted((changed & selected.keys()) | additions):
        if name not in after:
            print(f"已选文件被删除或改名，需先处理引用  {name}")
            continue
        data = download(after[name])
        updates[name] = data
        print(f"复核 {name}  影响范围  {'许可与分发' if name == 'LICENSE' else impact(name, cases)}")
        old = [] if name in additions else (folder / name).read_text(encoding="utf-8").splitlines()
        new = data.decode("utf-8").splitlines()
        print("\n".join(difflib.unified_diff(old, new, name, name, n=2, lineterm="")))

    optional = changed - selected.keys() - additions
    for name in sorted(optional):
        if name.endswith(".md") and name.startswith("skills/"):
            action = "新增候选" if name not in before else "移除" if name not in after else "修改"
            print(f"未选方法 · {action}  {name}")
    print(f"已选范围内有 {len(changed & selected.keys())} 项变化，指定新增 {len(additions)} 项，另有 {len(optional)} 项不会自动引入。")
    if selected.keys() - after.keys():
        raise ValueError("存在被移除的已选文件，保留原版本")
    if not accepted:
        extra = "".join(" --include " + name for name in sorted(additions))
        print(f"确认采纳已选原件的变化后运行 install.py --accept {commit}{extra}")
        return

    # All downloads and checks complete before touching the checkout.
    for name, content in updates.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
        selected[name] = after[name]
    pin.update(commit=commit, tree=current, version=version)
    path.write_bytes((json.dumps(pin, indent=2, ensure_ascii=False) + "\n").encode())
    print("已更新仓库中的原件和清单。核对 git diff 后运行 install.py 部署。")
