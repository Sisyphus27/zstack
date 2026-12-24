"""Small, project-bound MCP stdio adapter. The runtime owns all decisions."""
import json
import sys

from . import __version__


_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
_FIELDS = {
    "task": "任务 ID",
    "worker": "执行者 ID",
    "parent": "提案所服务的上级任务 ID",
    "title": "拟议的工作内容",
    "expected": "预期得到什么证据，能改变哪项判断",
    "reason": "提出这项工作的原因",
}


def _tool(action, description, required=(), optional=()):
    return {
        "name": "zstack_" + action,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": {
                key: {"type": "string", "minLength": 1, "description": _FIELDS[key]}
                for key in required + optional
            },
            "required": list(required),
            "additionalProperties": False,
        },
    }


_TOOLS = {spec["name"]: spec for spec in (
    _tool("status", "读取当前项目的目标、证据、阻塞项和下一步。"),
    _tool("brief", "读取单项任务及其与当前研究问题的关系。", ("task",)),
    _tool("propose", "记录待评估的工作建议，不授予执行权限。",
          ("parent", "title", "expected"), ("reason",)),
    _tool("dispatch", "为已获准的任务领取工单。此操作不会直接启动作业。", ("task", "worker")),
)}


def _error(code, message):
    return {"error": {"code": code, "message": message}}


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and "\x00" not in value


def _call(apply, db, binding, params):
    name = params.get("name")
    if not isinstance(name, str) or name not in _TOOLS:
        return _error(-32602, "Unknown tool")
    schema = _TOOLS[name]["inputSchema"]
    args = params.get("arguments", {})
    if (params.keys() - {"name", "arguments", "_meta"} or not isinstance(args, dict)
            or args.keys() - schema["properties"].keys()
            or set(schema["required"]) - args.keys()
            or not all(_text(v) for v in args.values())):
        return _error(-32602, f"Invalid arguments for {name}")
    action = name.removeprefix("zstack_")
    data = {"project": binding["project"]} if action == "status" else {**args, **binding}
    try:
        result = apply(db, action, data)
        # A native client can keep its child process open across a handoff.
        # Compare against the exact snapshot we would otherwise return.
        if action == "status" and any(result.get(k) != binding[k] for k in ("controller", "epoch")):
            raise ValueError("retired or inactive binding")
    except ValueError as exc:
        return {"result": {"isError": True, "content": [{"type": "text", "text": str(exc)}]}}
    text = json.dumps(result, ensure_ascii=False, allow_nan=False)
    return {"result": {"isError": False, "content": [{"type": "text", "text": text}]}}


def _reject_constant(value):
    raise ValueError(value)


def serve(db, project, controller, epoch, *, inp=None, out=None, outbox=False):
    """Serve a single client until EOF. Only a new process can change the binding."""
    from .runtime import apply

    if not _text(project) or not _text(controller) or type(epoch) is not int or epoch < 1:
        raise ValueError("Invalid project, controller or epoch")
    binding = dict(project=project, controller=controller, epoch=epoch)
    def operate(path, action, data):
        if not outbox or action in ("status","brief"):
            return apply(path, action, data)
        if action != "dispatch":
            raise ValueError("this station only accepts a supervised dispatch")
        # The read-only request and its feedback must refer to the same epoch.
        # Use this authorized brief, never a second, unbound status read.
        brief = apply(path, "brief", {**binding, "task":data["task"]}).copy()
        task = brief["task"]
        if task["state"] == "running" and data["worker"] == task.get("worker"):
            result = {"created": False, "brief": brief}
        elif data["worker"] not in task.get("workers", []):
            raise ValueError("dispatch not available")
        else:
            result = {"request": data, "pending": True}
        if "feedback" in brief:
            result["feedback"] = brief.pop("feedback")
        return result
    source = sys.stdin.buffer if inp is None else inp
    target = sys.stdout if out is None else out
    phase = "new"

    def reply(rid, body):
        # ASCII escapes preserve UTF-8 JSON across Windows console code pages.
        target.write(json.dumps({"jsonrpc": "2.0", "id": rid, **body}) + "\n")
        target.flush()

    for line in source:
        try:
            if isinstance(line, bytes):
                line = line.decode("utf-8")
            request = json.loads(line, parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            reply(None, _error(-32700, "Parse error"))
            continue
        if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
                or not _text(request.get("method"))
                or ("id" in request and type(request["id"]) not in (int, str))):
            reply(None, _error(-32600, "Invalid request"))
            continue
        method, params = request["method"], request.get("params", {})
        if "id" not in request:
            # An id-less tools/call must never change the project.
            if method == "notifications/initialized" and phase == "pending" and isinstance(params, dict):
                phase = "ready"
            continue
        if not isinstance(params, dict):
            body = _error(-32602, "Expected object parameters")
        elif method == "ping":
            body = {"result": {}}
        elif method == "initialize":
            version = params.get("protocolVersion")
            if phase != "new":
                body = _error(-32600, "Already initialized")
            elif not _text(version):
                body = _error(-32602, "Missing protocolVersion")
            else:
                body = {"result": {
                    "protocolVersion": version if version in _VERSIONS else _VERSIONS[0],
                    "serverInfo": {"name": "zstack", "version": __version__},
                    "capabilities": {"tools": {}},
                }}
                phase = "pending"
        elif phase != "ready":
            body = _error(-32002, "Not initialized")
        elif method == "tools/list":
            body = {"result": {"tools": list(_TOOLS.values())}}
        elif method == "tools/call":
            try:
                body = _call(operate, db, binding, params)
            except Exception:
                # Do not expose database paths or a traceback on the MCP stream.
                body = _error(-32603, "Internal error")
        else:
            body = _error(-32601, "Method not found")
        reply(request["id"], body)
