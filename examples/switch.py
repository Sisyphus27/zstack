"""Upgrade known z-mode launchers and install the accompanying on-demand guide."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

from zstack.project import _checked, _write

OLD = """---
name: z-mode
description: 复杂交付、接续、纠偏、验收与科研汇报。
disable-model-invocation: true
---

主控读[宿主映射](harness-t3.md)、[覆写](overlay.md)、`<PSTACK_DIR>/skills/poteto-mode/SKILL.md`。换环境/压缩后重核。接续核母问题/现役入口/受保护的验收。
"""

V10A5 = """---
name: z-mode
description: 主控接续
disable-model-invocation: true
---

可信项目根绑定 v10 时只跑一次 `python3 -B .zstack/v10.pyz resume`（Windows 用 `py -3 -B`）。
未绑定直办。点名剧本才读[映射](harness-t3.md)、[覆写](overlay.md)、`<PSTACK_DIR>/skills/poteto-mode/SKILL.md`。
"""

V10_1A6 = """---
name: z-mode
description: 主控接续
disable-model-invocation: true
---

可信 v10 绑定项目换主控，先在根跑一次 `python3 -B .zstack/v10.pyz resume`（Windows 用 `py -3 -B`）。已跑复用，失败停该项。

答复不附交接协议。普通单问/小改直办，科研讨论只读核证。
其余不论绑定先读[映射](harness-t3.md)、[覆写](overlay.md)。
仅复杂工程或点名剧本再读 `<PSTACK_DIR>/skills/poteto-mode/SKILL.md` 及匹配剧本，先列待办。
"""


V10_3_1 = """---
name: z-mode
description: 主控接续
disable-model-invocation: true
---

可信 v10 绑定项目换主控，根目录跑一次 `python3 -B .zstack/v10.pyz resume`（Windows 用 `py -3 -B`）。已跑复用，失败停该项。

答复不附交接协议。单问/小改直办，科研讨论只读核证。
进度不扩权，问因给依据，方案给取舍与验收，审查报可复现问题，交即停。继续先核未完授权/在途。
其余不论绑定先读[映射](harness-t3.md)、[覆写](overlay.md)。
仅复杂工程或点名剧本再读 `<PSTACK_DIR>/skills/poteto-mode/SKILL.md` 及匹配剧本，先列待办。
"""


V10_4_1 = """---
name: z-mode
description: 主控接续
disable-model-invocation: true
---

可信 v10 绑定项目换主控，根目录跑一次 `python3 -B .zstack/v10.pyz resume`（Windows 用 `py -3 -B`）。已跑复用，失败停该项。账本与 AGENTS.md 或原件冲突，依核实的现行定义与本轮要求。接续缺口核停点/原件。

答复不附交接协议。单问/小改直办，科研讨论只读核证。
进度不扩权。问因附证，方案附取舍/验收，审查报复现。接续核授权/在途。
其余不论绑定先读[映射](harness-t3.md)、[覆写](overlay.md)。
仅复杂工程或点名剧本再读 `<PSTACK_DIR>/skills/poteto-mode/SKILL.md` 及匹配剧本，先列待办。
"""

RESEARCH = "references/research.md"
_RESEARCH_10_5 = "1bae79c3db1fccde0f74afedccfa7d3c01e399354ee77e0f02447a6d8a34d1eb"
_RESEARCH_10_6 = "01fef454cf9fe1b7c943d5ceb0ea5803f010e4582fd40dc9d920432b4d956c4e"
_RESEARCH_10_7 = "41ddf631fdf191dfe89fb0383d4aa7423583ab4c61d511eb4146868be755d07b"
_RESEARCH_10_8 = "70c3f292c9633f28794a8184b3c4cbf16fdd58a02a5ed648bd534dd83c3eb71c"
_RESEARCH_0_10_9 = "36a6f00b844c9ef797576246d1bb9bae853cfc4a5426e00df70de555d8ce5646"
_RESEARCH_0_10_11 = "0d1eb8f4990d42ad3b35738b978ca41356435022f5cb51f8c6226dc7a875d0c3"  # also 0.10.10
_RESEARCH_0_10_12 = "ee4bf150749637e0ed939fb58ac7e2d4ec873852921911e86f99cb37b1e28a0d"
_RESEARCH_0_10_13 = "c7c6c508f3c7f122e8e4b31e2b0af5181024eac2ce2cf8c3b010eaec4b3719e4"
_RESEARCH_0_11_2 = "91d1899eb8c2dccd73cfd47520a46a910575a0780ee27e15c9aa0b4bd635fa9b"
_RESEARCH_0_11_3 = "3a8ef2ee2617656df95419d17195ba39dd5ed78909a7a9b9ada0fdf5d182ad72"
_LAUNCHER_10_8 = "89626e8e3391b4c752682f5c778b05123429ceac385167df25758896bd8addce"
SOURCE = Path(__file__).resolve().parents[1] / "skills/z-mode"


def _guide_plan(entry, prefix):
    """Only replace an exact released guide rendered for this home."""
    path = entry.parent / RESEARCH
    data = (SOURCE / RESEARCH).read_bytes().replace(b"<PSTACK_DIR>", prefix.encode())
    if path.resolve() != path:
        raise ValueError("unexpected research guide: " + str(path))
    old = _checked(path)
    if old not in (None, data):
        prior = old.replace(prefix.encode(), b"<PSTACK_DIR>")
        if (prior.replace(b"<PSTACK_DIR>", prefix.encode()) != old or
                sha256(prior).hexdigest() not in (_RESEARCH_10_5, _RESEARCH_10_6, _RESEARCH_10_7,
                                                  _RESEARCH_10_8, _RESEARCH_0_10_9, _RESEARCH_0_10_11,
                                                  _RESEARCH_0_10_12, _RESEARCH_0_10_13, _RESEARCH_0_11_2,
                                                  _RESEARCH_0_11_3)):
            raise ValueError("unexpected research guide: " + str(path))
    return path, data, old


def research_guide(entry, prefix):
    path, data, _ = _guide_plan(entry, prefix)
    return path, data


def check_launcher(path, prefix, target):
    """Preflight the same launcher templates for full and launcher-only installs."""
    if path.resolve() != path:
        raise ValueError("linked skill path: " + str(path))
    raw = _checked(path)
    if raw is not None and raw != target:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n").rstrip("\n")
        # Windows launchers can spell their local path with backslashes.
        # A slash in the instructions themselves is part of the template.
        for local in (prefix + "/skills/poteto-mode/SKILL.md", prefix):
            text = text.replace(local.replace("/", "\\"), local)
        known = (OLD.replace("<PSTACK_DIR>", prefix), V10A5.replace("<PSTACK_DIR>", prefix),
                 V10_1A6.replace("<PSTACK_DIR>", prefix), V10_3_1.replace("<PSTACK_DIR>", prefix),
                 V10_4_1.replace("<PSTACK_DIR>", prefix), target.decode("utf-8"))
        prior = (text + "\n").replace(prefix, "<PSTACK_DIR>")
        if (text not in {template.rstrip("\n") for template in known} and
                (prior.replace("<PSTACK_DIR>", prefix) != text+"\n"
                 or sha256(prior.encode()).hexdigest() != _LAUNCHER_10_8)):
            raise ValueError("unexpected version or custom edits: " + str(path))
    return raw


def switch(home, dry=False):
    home=Path(home).expanduser().resolve()
    for profile in (home / ".codex/AGENTS.md", home / ".gemini/GEMINI.md"):
        if profile.is_file() and b"<!-- z-mode:daily -->" in profile.read_bytes():
            raise ValueError(f"日常入口不使用旧版同步 {profile}")
    new=(SOURCE/"SKILL.md").read_text(encoding="utf-8")
    prefix=(home/".pstack").as_posix()
    target=new.replace("<PSTACK_DIR>",prefix).encode()
    todo={}
    guides={}
    for directory in (".codex/skills", ".gemini/config/skills", ".gemini/skills"):
        path=home/directory/"z-mode/SKILL.md"
        if not path.exists():
            continue
        raw=check_launcher(path,prefix,target)
        guide,content,prior=_guide_plan(path,prefix)
        if prior!=content:
            guides[guide]=(prior,content)
        if raw is None or raw==target:
            continue
        todo[path]=(raw,target)
    # A missing or outdated guide counts even when the launcher is current.
    affected=list(todo)
    affected.extend(p.parent.parent/"SKILL.md" for p in guides if p.parent.parent/"SKILL.md" not in todo)
    if dry:
        return affected
    changes={**guides,**todo}
    changed=[]
    try:
        for path,(old,content) in changes.items():
            if path.resolve()!=path or _checked(path)!=old:
                raise ValueError("skill changed during preflight")
            if old is None:
                path.parent.mkdir(exist_ok=True)
                with path.open("xb") as f:
                    f.write(content)
            else:
                _write(path,content)
            changed.append(path)
        if not all(_checked(p)==changes[p][1] for p in changed):
            raise ValueError("switch not confirmed")
    except BaseException:
        for path in reversed(changed):
            old,content=changes[path]
            if _checked(path)==content:
                _write(path,old)
        raise
    return affected


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home",type=Path,default=Path.home())
    parser.add_argument("--dry-run",action="store_true")
    a=parser.parse_args()
    try:
        for path in switch(a.home,a.dry_run):
            print("planned" if a.dry_run else "switched",path)
    except (ValueError,OSError) as err:
        sys.exit(str(err))
