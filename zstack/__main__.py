"""zstack — run with python3 -B -m zstack from the checkout or runtime directory."""
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

from .plan import encode
from .runtime import apply
from .view import render


def load_file(file):
    def pairs(items):
        obj = dict(items)
        if len(obj)!=len(items):
            raise ValueError("duplicate JSON key")
        return obj

    content = sys.stdin.buffer.read(8388609) if file=="-" else Path(file).read_bytes()
    if len(content)>8388608:
        raise ValueError("input larger than 8 MiB")
    obj = json.loads(content,object_pairs_hook=pairs)
    encode(obj)
    if not isinstance(obj,dict):
        raise ValueError("expected a JSON object")
    return obj


def sync(db,project,t3,parent=None):
    """Poll local bound threads only, never guess an environment or launch an agent."""
    from .local_t3 import snapshot, discover
    status=apply(db,"status",{"project": project})
    tasks=status["tasks"]
    results={}
    for task in tasks:
        if task["state"] == "missing":
            if not task.get("thread") or not task.get("attempt"):
                continue
        elif task["state"] not in ("running","review","accepted","held"):
            continue
        try:
            if not task.get("thread"):
                child=discover(t3,parent,task["attempt"]) if parent else None
                if not child:
                    results[task["id"]]={"state":"unbound"}
                    continue
                task=apply(db,"bind",dict(project=project,task=task["id"],attempt=task["attempt"],
                                          controller=status["controller"],epoch=status["epoch"],thread=child))
            snap=snapshot(t3,task["thread"])
            res=apply(db,"ingest",dict(project=project,task=task["id"],attempt=task["attempt"],snapshot=snap))
            results[task["id"]] = dict(received=res["received"],state=res.get("task",{}).get("state","stale"),
                                       incomplete=res.get("incomplete",False))
        except ValueError as err:
            results[task["id"]]={"error":str(err)}
    from .runtime import sync_retired
    results.update(sync_retired(db, project, t3, status["retired_attempts"]))
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(required=True,dest="action")
    for op in ("init","status","resume","history","call","sync","watch","mcp","station","monitor","context"):
        p=sub.add_parser(op)
        p.add_argument("--db",required=True)
        p.add_argument("--project",required=True)
        if op in ("monitor","context"):
            p.add_argument("--directory",required=True)
            p.add_argument("--parent",required=True)
        if op=="monitor":
            p.add_argument("--t3-db",required=True)
            p.add_argument("--interval",type=float,default=10)
            p.add_argument("--since",help="explicit UTC start, otherwise first activation")
            p.add_argument("--once",action="store_true")
            p.add_argument("--require-context",nargs=2,metavar=("PROVIDER","SESSION"),
                           help="also require an output from the selected session for the current decision")
            p.add_argument("--guard-execution",action="store_true",help="require live observation at action release and reservation")
            p.add_argument("--ingest-bound",action="store_true",help="also poll bound direct work receipts")
        if op=="context":
            p.add_argument("--provider",choices=("codex","antigravity"),required=True)
            p.add_argument("--template",action="store_true",help="print a configuration fragment, never install")
            p.add_argument("--session",required=True,help="specific provider session or conversation")
        if op in ("init","mcp","station","monitor","context"):
            p.add_argument("--controller", required=True)
        if op=="init":
            p.add_argument("--plan", required=True)
        if op in ("mcp","station","monitor","context"):
            p.add_argument("--epoch",type=int,required=True)
        if op=="station":
            p.add_argument("--directory",required=True)
            p.add_argument("--outbox",action="store_true",help="ask a local host for a pre-authorized ticket")
            p.add_argument("--codex",action="store_true",help="also write a project-local MCP definition")
        if op=="resume":
            p.add_argument("--json",action="store_true",help="read the complete handoff")
        if op=="history":
            p.add_argument("--after",type=int,default=0)
        if op in ("sync","watch"):
            p.add_argument("--t3-db",required=True)
            p.add_argument("--parent",help="Discover matching direct children under this T3 parent only")
        if op=="watch":
            p.add_argument("--interval",type=float,default=5)
        if op=="call":
            p.add_argument("operation",choices=("brief","dispatch","bind","ingest","verify","release",
                                                "focus","propose","handoff","revise","amend","reconcile","record","update"))
            p.add_argument("--input",default="-",help="UTF-8 JSON file or - for stdin")
    args=parser.parse_args()
    db,pr,op=args.db,args.project,args.action
    d={"project":pr}
    if op=="monitor":
        from .monitor import run
        return run(args)
    if op=="context":
        from .context import run
        return run(args)
    if op=="station":
        from .station import prepare
        current=apply(db,"status",d)
        if args.epoch not in (current["epoch"], current["epoch"]+1):
            raise ValueError("expected the current or immediately following epoch")
        if args.epoch==current["epoch"] and args.controller!=current["controller"]:
            raise ValueError("incorrect current controller")
        prepare(args.directory,db,pr,args.controller,args.epoch,codex=args.codex,outbox=args.outbox)
        print(encode({"prepared":True,"epoch":args.epoch,"controller":args.controller}))
        return
    if op=="mcp":
        from .bridge import serve
        current=apply(db,"status",d)
        if current["controller"]!=args.controller or current["epoch"]!=args.epoch:
            raise ValueError("stale MCP binding")
        serve(db,pr,args.controller,args.epoch)
        return
    if op in ("watch","sync"):
        if op=="sync":
            results=sync(db,pr,args.t3_db,args.parent)
            print(encode(results))
            if any("error" in r for r in results.values()):
                raise SystemExit(1)
            return
        if not 0.25<=args.interval<=3600:
            raise ValueError("invalid poll interval")
        previous=None
        while True:
            results=sync(db,pr,args.t3_db,args.parent)
            if results!=previous:
                print(encode(results),flush=True)
            previous=results
            time.sleep(args.interval)
    if op=="resume":
        result = apply(db,"resume",d)
        print(encode(result) if args.json else render(result))
        return
    if op=="call":
        op=args.operation
        payload=load_file(args.input)
        if "project" in payload:
            raise ValueError("use --project only")
        d.update(payload)
    elif op=="init":
        d.update(controller=args.controller,plan=load_file(args.plan))
    elif op=="history":
        d.update(after=args.after)
    print(encode(apply(db,op,d)))


if __name__=="__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        main()
    except (ValueError,OSError,sqlite3.Error,RecursionError) as exc:
        sys.exit("zstack: "+str(exc))
    except KeyboardInterrupt:
        sys.exit(130)
