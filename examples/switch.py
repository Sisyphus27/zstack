"""Retire only recognized v9 z-mode launchers, leaving project content and manual tools intact."""
import argparse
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

def switch(home, dry=False):
    home=Path(home).expanduser().resolve()
    new=(Path(__file__).resolve().parents[1]/"skills/z-mode/SKILL.md").read_text(encoding="utf-8")
    prefix=(home/".pstack").as_posix()
    target=new.replace("<PSTACK_DIR>",prefix).encode()
    prior=OLD.replace("<PSTACK_DIR>",prefix)
    todo={}
    for directory in (".codex/skills", ".gemini/config/skills", ".gemini/skills"):
        path=home/directory/"z-mode/SKILL.md"
        if not path.exists():
            continue
        if path.resolve()!=path:
            raise ValueError("linked skill path: "+str(path))
        raw=_checked(path)
        if raw==target:
            continue
        if raw.decode("utf-8-sig").replace("\r\n","\n").replace("\\","/").strip()!=prior.strip():
            raise ValueError("unexpected version or custom edits: "+str(path))
        todo[path]=raw
    if dry:
        return list(todo)
    changed=[]
    try:
        for path,old in todo.items():
            if _checked(path)!=old:
                raise ValueError("skill changed during preflight")
            _write(path,target)
            changed.append(path)
        if not all(_checked(p)==target for p in changed):
            raise ValueError("switch not confirmed")
    except BaseException:
        for path in reversed(changed):
            if _checked(path)==target:
                _write(path,todo[path])
        raise
    return changed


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
