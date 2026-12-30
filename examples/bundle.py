"""Build a self-contained, inspectable Python zipapp for one trusted project."""
from pathlib import Path
import argparse
from tempfile import TemporaryDirectory
import zipfile

from zstack.plan import encode, validate, project_key, text


def bundle(spec, destination):
    validate(spec["plan"])
    project_key(spec["project"])
    text(spec["focus"],"focus")
    if spec["task"] not in [x["id"] for x in spec["plan"]["tasks"]]:
        raise ValueError("missing default task")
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
    p.add_argument("out",nargs="?",type=Path)
    p.add_argument("--activate",type=Path,metavar="DIR",help="build and activate a new project")
    args=p.parse_args()
    if args.out is None and args.activate is None:
        p.error("specify an output file or --activate DIR")
    from zstack.__main__ import load_file
    from zstack.project import activate
    spec=load_file(args.seed)
    if args.out is not None:
        bundle(spec,args.out)
        if args.activate is not None:
            print(encode(activate(args.out,args.activate)))
    else:
        with TemporaryDirectory() as directory:
            archive=Path(directory)/"project.pyz"
            bundle(spec,archive)
            print(encode(activate(archive,args.activate)))
