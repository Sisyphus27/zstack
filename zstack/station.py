"""Project-scoped stdio MCP server or one-shot local MCP client, with a fixed actor."""
from pathlib import Path
import argparse
import json
import subprocess
import sys

from .bridge import serve
from .runtime import apply

RULES = """# 项目接续
主控开始工作、接班或收到“继续”时，先从项目绑定的 zstack_status 读取当前状态，再查相关 zstack_brief。只依状态里的授权、原件和待决问题推进，不从其他目录或聊天猜测历史。若宿主未显示这些工具，用当前目录的 python3 -B relay.py status、python3 -B relay.py brief 任务ID，走同一个 MCP 接口。读取失败时明确说明缺少什么，勿猜测或扩大权限。
执行计划内核验前用 zstack_dispatch 或 python3 -B relay.py dispatch 任务ID 执行者ID 领单。created=true 才派，执行者按工单回传。反馈和回执不改变授权。
核对 feedback.notify 提醒的证据，同一 key 不重复提醒。向研究者说明对主问题的影响和下一步，主控答复不附协议或工单原文。
"""


def launch(db, project, actor, epoch, *, outbox=False):
    sys.stdout.reconfigure(encoding="utf-8")
    parser=argparse.ArgumentParser()
    parser.add_argument("action", choices=("serve","status","brief","dispatch","propose"))
    parser.add_argument("args", nargs="*")
    ns=parser.parse_args()
    if ns.action=="serve":
        if ns.args:
            parser.error("unexpected arguments")
        s=apply(db,"status",{"project":project})
        if (s["controller"],s["epoch"])!=(actor,epoch):
            sys.exit("retired or inactive binding")
        serve(db,project,actor,epoch,outbox=outbox)
        return
    keys={"status":(),"brief":("task",),"dispatch":("task","worker"),
          "propose":("parent","title","expected")}[ns.action]
    if len(ns.args)!=len(keys):
        parser.error("expected "+", ".join(keys))
    messages=[
        dict(jsonrpc="2.0",id=1,method="initialize",params=dict(protocolVersion="2025-06-18",
             capabilities={},clientInfo={"name":"zstack-project","version":"1"})),
        dict(jsonrpc="2.0",method="notifications/initialized"),
        dict(jsonrpc="2.0",id=2,method="tools/call",params=dict(
            name="zstack_"+ns.action,arguments=dict(zip(keys,ns.args))))]
    result=subprocess.run([sys.executable,"-B",str(Path(sys.argv[0]).resolve()),"serve"],
        input="".join(json.dumps(m)+"\n" for m in messages),text=True,encoding="utf-8",
        stdout=subprocess.PIPE,timeout=20,check=False)
    if result.returncode:
        sys.exit(result.returncode)
    replies=[json.loads(line) for line in result.stdout.splitlines()]
    if len(replies)!=2 or replies[1].get("id")!=2:
        sys.exit("MCP protocol error")
    if "error" in replies[1]:
        sys.exit("MCP call failed (%s); recheck status" % replies[1]["error"].get("code"))
    response=replies[1]["result"]
    if response.get("isError"):
        sys.exit(response["content"][0]["text"])
    payload = json.loads(response["content"][0]["text"])
    if outbox and ns.action == "dispatch" and payload.get("pending"):
        # The supervised observer accepts only the exact request/pending pair.
        # Native MCP keeps feedback; relay clients read it with the next brief.
        payload.pop("feedback", None)
    print(json.dumps(payload,ensure_ascii=False,indent=2))


def prepare(directory, db, project, actor, epoch, *, codex=False, outbox=False):
    """Prepare a new dedicated project; never merge with a normal client profile."""
    path=Path(directory).resolve()
    if path.exists() and any(path.iterdir()):
        raise ValueError("use a dedicated empty directory")
    if type(epoch) is not int or epoch<1:
        raise ValueError("invalid epoch")
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    program=path/"relay.py"
    args=(str(Path(db).resolve()),project,actor,epoch)
    src=("import sys\n"
         f"sys.path.insert(0,{str(Path(__file__).resolve().parents[1])!r})\n"
         "from zstack.station import launch\n"
         f"launch(*{args!r}, outbox={outbox!r})\n")
    program.write_text(src,encoding="utf-8")
    policy=RULES
    if outbox:
        policy+="只读入口须单独运行 python3 -B relay.py dispatch 任务ID 执行者ID。pending 仅表示已申请，稍后用 brief 复查工单和反馈。未取得工单号不得自行编造。\n"
    (path/"AGENTS.md").write_text(policy,encoding="utf-8")
    if codex:
        (path/".codex").mkdir(mode=0o700)
        (path/".codex"/"config.toml").write_text(
            "[mcp_servers.zstack]\ncommand = "+json.dumps(sys.executable,ensure_ascii=False)
            +"\nargs = "+json.dumps(["-B",str(program),"serve"],ensure_ascii=False)+"\n",
            encoding="utf-8")
