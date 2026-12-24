"""Offline end-to-end rehearsal. Every MCP exchange uses a fresh process.

SQLite T3 rows are artificial and created exclusively in a new sandbox.
The controller, verification, durable state and actual file writer are real.
"""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

from zstack.runtime import apply
from zstack.__main__ import sync
from zstack.local_t3 import snapshot
from zstack.executor import execute

ROOT = Path(__file__).resolve().parent.parent
PLAN = json.loads((ROOT/"examples/research.json").read_text(encoding="utf-8"))


def cli(db, op, *args):
    return subprocess.check_output(
        [sys.executable,"-B","-m","zstack",op,"--db",str(db),"--project","study",*args],
        cwd=ROOT,encoding="utf-8")


def mcp(db, name, epoch, *calls):
    packets = [
        dict(jsonrpc="2.0",id=1,method="initialize",params=dict(protocolVersion="2025-06-18",
             capabilities={},clientInfo={"name":"offline-rehearsal","version":"1"})),
        dict(jsonrpc="2.0",method="notifications/initialized")]
    for n,(tool,args) in enumerate(calls,2):
        packets.append(dict(jsonrpc="2.0",id=n,method="tools/call",
                            params=dict(name="zstack_"+tool,arguments=args)))
    raw=subprocess.check_output(
        [sys.executable,"-B","-m","zstack","mcp","--db",str(db),"--project","study",
         "--controller",name,"--epoch",str(epoch)],
        input="".join(json.dumps(p)+"\n" for p in packets),cwd=ROOT,encoding="utf-8")
    results=[]
    for line in raw.splitlines()[1:]:
        r=json.loads(line)["result"]
        if r["isError"]:
            raise RuntimeError(r["content"][0]["text"])
        results.append(json.loads(r["content"][0]["text"]))
    if len(results)!=len(calls):
        raise RuntimeError("missing protocol replies")
    return results


def fixture(path):
    if path.exists():
        raise ValueError("demo requires a fresh directory")
    db=sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE orchestration_v2_projection_runs(thread_id,run_id,ordinal,status);
        CREATE TABLE orchestration_v2_projection_turn_items(thread_id,run_id,ordinal,type,status,payload_json);
        CREATE TABLE orchestration_v2_projection_messages(thread_id,run_id,message_id,role,streaming,payload_json,created_at);
        CREATE TABLE orchestration_v2_projection_subagents(thread_id,child_thread_id);
        """)
    db.close()


def worker(path, order, status, *, kind=None, summary="", facts=None):
    a=order["brief"]["task"]["attempt"]
    child="demo-"+a
    message=summary
    if kind:
        message="ZSTACK/1 "+json.dumps(dict(attempt=a,kind=kind,summary=summary,facts=facts or {}))
    conn=sqlite3.connect(path)
    try:
        with conn:
            conn.execute("INSERT INTO orchestration_v2_projection_subagents VALUES('P',?)",(child,))
            conn.execute("INSERT INTO orchestration_v2_projection_runs VALUES(?,'r',1,?)",(child,status))
            for n,role,body in [(0,"user",order["brief"]["instruction"]),(1,"assistant",message)]:
                conn.execute("INSERT INTO orchestration_v2_projection_messages VALUES(?,'r',?,?,0,?,?)",
                             (child,str(n),role,json.dumps({"text":body}),n))
            conn.execute("""INSERT INTO orchestration_v2_projection_turn_items
                         VALUES(?,'r',1,'assistant_message','completed',?)""",(child,json.dumps({"messageId":"1"})))
    finally:
        conn.close()
    return child


def require(success, message):
    if not success:
        raise RuntimeError(message)


def rehearse(folder):
    db=folder/"ledger.db"
    src=folder/"synthetic-t3.db"
    fixture(src)
    old=dict(project="study",controller="first",epoch=1)
    new=dict(project="study",controller="second",epoch=2)
    apply(db,"init",dict(old,plan=PLAN))
    # A detour, a diagnostic, a baseline and a slow independent measurement.
    detour,signal,refusal,slow=mcp(db,"first",1,
        ("propose",dict(parent="latency",title="重写索引器",expected="缩短耗时")),
        ("dispatch",dict(task="sensitivity",worker="node-a")),
        ("dispatch",dict(task="baseline",worker="node-b")),
        ("dispatch",dict(task="latency",worker="node-c")))
    require(detour["state"]=="parked","detour advanced")
    worker(src,refusal,"completed",summary="此委派未被接受。")
    worker(src,signal,"running",kind="counter",summary="四批查询的首条结果均未改变。",
           facts={"batches":4,"changed":0})
    first=sync(db,"study",src,"P")
    require(first["baseline"]["state"]=="missing","completion incorrectly accepted")
    require(first["sensitivity"]["state"]=="held","early counter missed")
    # The parent client is gone. A fresh process receives no transcript or child identifiers.
    current,=mcp(db,"first",1,("status",{}))
    retry=next(t for t in current["tasks"] if t["id"]=="baseline")
    require(retry["workers"]==["node-c"],"failed worker selected")
    order,=mcp(db,"first",1,("dispatch",dict(task="baseline",worker=retry["workers"][0])))
    worker(src,order,"completed",kind="result",summary="对照两侧样本标识一致。",facts={"same_input":True})
    sync(db,"study",src,"P")
    # The verifier inspects the underlying sample identifiers, independently of the message.
    records=folder/"paired.json"
    records.write_text('{"base":[1,2,3,4],"variant":[1,2,3,4]}',encoding="utf-8")
    rows=json.loads(records.read_text(encoding="utf-8"))
    apply(db,"verify",dict(old,task="baseline",attempt=order["brief"]["task"]["attempt"],
          source="paired.json",facts={"same_input":rows["base"]==rows["variant"]}))
    apply(db,"handoff",dict(old,to="second",reason="切换主控，保留原始问题和未处理的反证"))
    late=worker(src,slow,"completed",kind="result",summary="旧任务延迟达标",facts={"seconds":2})
    stale=apply(db,"ingest",dict(project="study",task="latency",attempt=slow["brief"]["task"]["attempt"],
                                snapshot=snapshot(src,late)))
    require(stale.get("state")=="stale","old result updated new state")
    after,=mcp(db,"second",2,("status",{}))
    require(after["goal"]==PLAN["goal"] and after["discuss"] and after["eligible"]==["export"],
            "incomplete handoff")
    def publish():
        with (folder/"comparison.csv").open("x",encoding="utf-8") as out:
            out.write("sample\n"+"".join(str(i)+"\n" for i in rows["base"]))
        return {"rows":len(rows["base"])}
    forbidden=[]
    callbacks={("study",1,"export"):publish, ("study",1,"expand"):lambda:forbidden.append(1)}
    def remeasure(row):
        data = json.loads(records.read_text(encoding="utf-8"))
        return dict(source="paired.json", facts={"same_input":data["base"]==data["variant"]})
    def run(name):
        return execute(db,dict(new,task=name),refresh=lambda r:snapshot(src,r["thread"]),handlers=callbacks,
                       remeasure=remeasure)
    try:
        run("expand")
    except ValueError:
        pass
    else:
        raise RuntimeError("blocked action ran")
    require(not forbidden,"expanded unexpectedly")
    require(run("export")["started"] and not run("export")["started"],"duplicate export")
    require((folder/"comparison.csv").read_text().splitlines()==["sample","1","2","3","4"],"bad export")
    return dict(test="offline synthetic T3 · real stdio and SQLite",extra_task=detour["state"],
                completion_without_receipt=first["baseline"]["state"],mid_run=first["sensitivity"]["state"],
                previous_controller=stale["state"],expansion_calls=len(forbidden),export_files=1,
                resume=cli(db,"resume").strip())


if __name__=="__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        result = rehearse(Path(tmp))
        if "--json" in sys.argv:
            print(json.dumps(result,indent=2,ensure_ascii=False))
        else:
            print("合成研究演练 · 新主控接续\n")
            print(result["resume"])
            print("\n演练检查通过。扩大试验启动 0 次，独立导出 1 份。")
            print("演练使用模拟会话，已通过独立进程核对 MCP 和工作流状态。")
