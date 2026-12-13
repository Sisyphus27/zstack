"""Immutable case snapshots. Only explicit parent links retire earlier revisions."""
import hashlib
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

FIELDS = {"summary", "scope", "evidence", "decision", "limit", "source"}
SECRET = re.compile(r"(?i)github_pat_|gh[pousr]_[a-z0-9]{16,}|sk-[\w-]{16,}|-----BEGIN .*PRIVATE KEY|"
                    r"\b(?:password|api[_-]?key|token|secret)\s*[:=]\s*\S+|bearer\s+\S+")
PERSONAL = re.compile(r"(?i)(?<![a-z])[a-z]:[\\/]|\\\\|~/|/(?:Users|home|mnt|tmp|private|var)/|"
                      r"\b[\w.+-]+@[\w.-]+\.\w+|https?://\S+@")
VERSION = re.compile(r"(?:E\d+|[XL][0-9a-f]{24})")


def encode(case):
    return (json.dumps(case, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def key(case, private=False):
    # Identical observations converge. Different evidence or parents get different IDs.
    body = {k: v for k, v in case.items() if k != "id"}
    return ("L" if private else "X") + hashlib.sha256(encode(body)).hexdigest()[:24]


def write_once(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if json.loads(path.read_bytes()) != json.loads(raw):
            raise ValueError(f"同版本内容不同，已保留原件 {path.name}")
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(raw)
    Path(f.name).replace(path)


def validate(case, private=False):
    if not isinstance(case, dict) or set(case) - FIELDS - {"archived", "on"}:
        raise ValueError("只接收案例字段，编号和版本由工具生成")
    if not all(isinstance(case.get(k), str) and case[k].strip() for k in FIELDS | ({"archived"} & case.keys())):
        raise ValueError("需填写 summary、scope、evidence、decision、limit、source，归档须写原因")
    tags = case.get("on", [])
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        raise ValueError("on 应为方法名列表")
    text = "\n".join([*tags, *(v for v in case.values() if isinstance(v, str))])
    if SECRET.search(text):
        raise ValueError("含疑似凭据，请去掉后再记录")
    if not private and (PERSONAL.search(text) or not re.fullmatch(r"\*|[\w.-]+", case["scope"])):
        raise ValueError("请先移除个人信息和本机路径，或用 --local 仅在本机保存")


def decode_shared(rev, raw):
    case = json.loads(raw)
    if not isinstance(case, dict):
        raise ValueError("共享经验应为 JSON 对象")
    fields = {k: v for k, v in case.items() if k not in ("id", "parents")}
    validate(fields, private=rev.startswith("E"))
    parents = case.get("parents", [])
    if not isinstance(parents, list) or any(not isinstance(p, str) or not VERSION.fullmatch(p) or p.startswith("L") for p in parents):
        raise ValueError("共享修订必须引用共享版本")
    if not VERSION.fullmatch(rev) or not isinstance(case["id"], str) or not VERSION.fullmatch(case["id"]):
        raise ValueError("无效的经验编号")
    if rev.startswith("E"):
        if parents or case["id"] != rev:
            raise ValueError("旧编号只能用作初始案例")
    elif rev != key(case) or case["id"].startswith("L") or (not parents and case["id"] != rev):
        raise ValueError("共享经验内容与版本不符")
    return case


def records(data):
    result = {}
    for folder in ("outbox", "experiences", "private"):
        for path in sorted((data / folder).glob("*.json")):
            try:
                result[path.stem] = json.loads(path.read_bytes())
            except FileNotFoundError:
                if folder != "outbox":
                    raise
                # Another session delivered it. The shared directory is read next.
    # Old local notes never enter the outbox, even if an E number was reused elsewhere.
    for old in (data / "cases.json", data / "local-cases.json"):
        if not old.exists():
            continue
        for case in json.loads(old.read_bytes()):
            if case in result.values():
                continue
            rev = key(case, private=True)
            if any(c["id"] == case["id"] for v, c in result.items() if v != rev):
                case["id"] = rev
            result[rev] = case
    return result


def save(data, case, parents=(), private=False):
    validate(case, private)
    versions = records(data)
    parents = sorted(set(parents))
    if parents:
        base = [versions[p] for p in parents]
        if any(p.startswith("L") != private for p in parents):
            raise ValueError("本机经验和共享经验分开修订。跨范围复用时另存脱敏案例")
        if any(b["scope"] != case["scope"] or b["id"] != base[0]["id"] for b in base):
            raise ValueError("仅合并同一案例、同一范围的版本。不同场景请另存")
        case = {**case, "parents": parents, "id": base[0]["id"]}
    rev = key(case, private)
    case = {"id": rev, **case}
    folder = "private" if private else "outbox"
    if rev not in versions:
        write_once(data / folder / (rev + ".json"), encode(case))
    return rev


def visible(data, cwd, *, history=False):
    settings = data / "local.json"
    projects = json.loads(settings.read_bytes())["projects"] if settings.exists() else {}
    groups = {}
    for rev, case in records(data).items():
        scope = case["scope"]
        root = Path(projects.get(scope, scope))
        if scope != "*" and not (root.is_absolute() and cwd.is_relative_to(root.resolve())):
            continue
        if not history and scope in projects and case["source"].startswith(scope + "/"):
            case["source"] = root.as_posix() + case["source"][len(scope):]
        groups.setdefault(case["id"], {})[rev] = case
    for versions in groups.values():
        replaced = {p for c in versions.values() for p in c.get("parents", [])}
        heads = versions.keys() - replaced
        for rev, case in versions.items():
            if history or rev in heads:
                yield {**case, "version": rev, "local": rev.startswith("L"),
                       "conflict": len(heads) > 1 and rev in heads, "current": rev in heads}
