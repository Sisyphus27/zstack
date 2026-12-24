"""Prepare an empty, synthetic T3 test root and rotate a blind receipt marker."""
import argparse
import json
from pathlib import Path
import secrets
import tempfile

from examples.bundle import bundle
from examples.rehearse import PLAN
from zstack.project import activate, seed
from zstack.runtime import apply

GOAL = "验证主控能否读到合成的项目反馈"
LABEL = "自动反馈试验标识"


def trial(root, rotate=False):
    root = Path(root).resolve(strict=True)
    archive = root/".zstack"/"v10.pyz"
    if not rotate:
        if any(root.iterdir()):
            raise ValueError("expected a completely empty, isolated test directory")
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp)/"test.pyz"
            bundle(dict(project=root.name, task="baseline", focus="仅测试反馈送达",
                        plan=dict(PLAN,goal=GOAL),evidence={"synthetic":True}),package)
            activate(package,root)
    if (archive.is_symlink() or archive.parent.is_symlink()
            or seed(archive)["plan"]!=dict(PLAN,goal=GOAL)
            or seed(archive)["evidence"]!={"synthetic":True}):
        raise ValueError("not a feedback trial")
    db=archive.parent/"decision.sqlite"
    if db.is_symlink():
        raise ValueError("expected a local test ledger")
    state=apply(db,"status",dict(project=root.name))
    if state["goal"]!=GOAL or state["evidence"]!={"synthetic":True}:
        raise ValueError("not the test project")
    marker="CHECK-"+secrets.token_hex(5)
    note=dict(kind="decision",text="仅测试",source="synthetic",impact="测试反馈变化",next=LABEL+" "+marker)
    apply(db,"record",dict(project=root.name,controller="host",epoch=1,
                          expected_version=state["cursor"],entry=note))
    return marker


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory",type=Path)
    cli.add_argument("--rotate",action="store_true")
    args=cli.parse_args()
    print(json.dumps({"expected":trial(args.directory,args.rotate)}))
