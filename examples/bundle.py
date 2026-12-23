"""Build a self-contained, inspectable Python zipapp for one trusted project."""
from pathlib import Path
import argparse
import json
import zipfile

from zstack.plan import encode, validate, key, text


def bundle(spec, destination):
    validate(spec["plan"])
    key(spec["project"])
    text(spec["focus"],"focus")
    if spec["task"] not in [x["id"] for x in spec["plan"]["tasks"] if "comparison" in x]:
        raise ValueError("missing comparison")
    if not isinstance(spec["evidence"],dict):
        raise ValueError("expected a bounded evidence object")
    data=encode(spec).encode()
    if len(data)>512*1024:
        raise ValueError("too much evidence")
    src=Path(__file__).resolve().parents[1]/"zstack"
    with zipfile.ZipFile(destination,"x",compression=zipfile.ZIP_DEFLATED) as out:
        out.writestr("__main__.py","from zstack.project import main\nraise SystemExit(main())\n")
        out.writestr("project.json",data)
        for f in sorted(src.glob("*.py")):
            if f.is_symlink():
                raise ValueError("linked source")
            out.write(f,"zstack/"+f.name)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("seed",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    bundle(json.loads(args.seed.read_bytes()),args.out)
