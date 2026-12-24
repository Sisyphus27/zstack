"""Prepare one independent blind receipt sample in a new empty T3 test root."""
import argparse
import json
from pathlib import Path
import secrets
import tempfile

from examples.bundle import bundle
from examples.rehearse import PLAN
from zstack.project import activate

GOAL = "验证主控能否读到合成的项目反馈"
LABEL = "自动反馈试验标识"


def trial(root, rotate=False):
    # The trusted question reaches both providers on ordinary prompts. Changing
    # it in place would retire the observer, so each sample gets a new binding.
    root = Path(root).resolve(strict=True)
    if not root.is_dir() or any(root.iterdir()):
        raise ValueError("each sample, including --rotate, requires a new empty test directory")
    marker="CHECK-"+secrets.token_hex(5)
    plan=dict(PLAN,goal=GOAL,question=LABEL+" "+marker)
    with tempfile.TemporaryDirectory() as tmp:
        package = Path(tmp)/"test.pyz"
        bundle(dict(project=root.name, task="baseline", focus="仅测试反馈送达",
                    plan=plan,evidence={"synthetic":True,"sample":2 if rotate else 1}),package)
        activate(package,root)
    return marker


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory",type=Path)
    cli.add_argument("--rotate",action="store_true",help="prepare sample 2 in another empty directory")
    args=cli.parse_args()
    print(json.dumps({"expected":trial(args.directory,args.rotate)}))
