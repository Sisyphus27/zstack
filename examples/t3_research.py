"""Render an opt-in T3 research workflow for explicitly named local projects.

No service call, trust change, trigger or activation. Write to a staging file,
review the binding, then install only on the intended server.
"""
import argparse
import hashlib
from importlib import resources
import json
from pathlib import Path
import re
import sys


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def registered(home, projects):
    """Pin a separate chat definition to the operator's local T3 environment."""
    from zstack.local_t3 import _open

    home = home.resolve(strict=True)
    data = home / "userdata"
    if data.resolve(strict=True) != data:
        raise ValueError("linked service directory")
    environment = (data / "environment-id").read_text("utf8").strip()
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,128}", environment):
        raise ValueError("invalid local environment")
    roots = {}
    with _open(data / "statev2.sqlite") as db:
        for project in projects:
            rows = db.execute("SELECT workspace_root FROM projection_projects "
                              "WHERE project_id=? AND deleted_at IS NULL LIMIT 2", (project,)).fetchall()
            if len(rows) != 1 or not Path(rows[0][0]).is_absolute():
                raise ValueError("project not registered here")
            path = Path(rows[0][0]).resolve(strict=True)
            if not path.is_dir() or home.is_relative_to(path) or path.is_relative_to(home):
                raise ValueError("need a separate local project folder")
            roots[project] = str(path)
    if any(Path(a).is_relative_to(b) for k, a in roots.items() for j, b in roots.items() if k != j):
        raise ValueError("overlapping project folders")
    return dict(environment=environment, roots=roots)


def chat_name(scope):
    # A stale loaded definition must not receive a new project's question.
    if "_pinned" in scope:
        return scope["_pinned"]
    config = json.dumps(scope, sort_keys=True).encode()
    source = template_text().encode()
    return "zstack-research-" + hashlib.sha256(config + source).hexdigest()[:24]


def previous_name(text, expected):
    """Only the exact previous v6 source, bound to the same current operator scope."""
    binding = next(line for line in expected.splitlines() if line.startswith("const scope = "))
    if binding not in text:
        raise ValueError("project or workflow changed")
    original = text.replace(binding, "const scope = /* operator binding */ null;", 1)
    source = re.sub(r'^workflow\("zstack-research-[0-9a-f]{24}",', 'workflow("zstack-research",',
                    original, count=1, flags=re.M)
    # 60c324c8. Reconstruct the workflow name too, not just its binding.
    if hashlib.sha256(source.encode()).hexdigest() != "970f2e56dde1bcba65e328e7d26aff69b9105f97e0cf0004a8c918ddc60b3b21":
        raise ValueError("project or workflow changed")
    config = binding.removeprefix("const scope = ").removesuffix(";")
    name = "zstack-research-" + hashlib.sha256((config + source).encode()).hexdigest()[:24]
    if source.replace('workflow("zstack-research",', 'workflow("' + name + '",') != original:
        raise ValueError("project or workflow changed")
    return name


def template_text():
    return resources.files("examples").joinpath("t3_research.ts").read_text("utf8")


def render(projects, model, effort, *, desk, runtime_mode="approval-required", chat_home=None,
           managed_chat=False, default_projects=()):
    """Only operator-supplied configuration can choose a project or provider."""
    if (not projects or desk in projects
            or any(not re.fullmatch(r"[\w:-]{1,128}", p) for p in [desk, *projects])):
        raise ValueError("use registered T3 project IDs, not paths")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", model):
        raise ValueError("expected a Codex model ID")
    if effort not in ("low", "medium", "high", "xhigh"):
        raise ValueError("invalid effort")
    if runtime_mode not in ("approval-required", "auto"):
        raise ValueError("invalid runtime mode")
    scope = dict(desk=desk, projects=sorted(set(projects)), runtimeMode=runtime_mode,
                 model=dict(instanceId="codex", model=model,
                            options=[dict(id="reasoningEffort", value=effort)]))
    if managed_chat and chat_home is None:
        raise ValueError("managed chat requires a local chat binding")
    if (not isinstance(default_projects, (list, tuple))
            or any(p not in projects for p in default_projects)
            or (default_projects and chat_home is None)):
        raise ValueError("defaults require explicitly registered chat projects")
    template = template_text()
    if chat_home is not None:
        scope["chat"] = registered(chat_home, [desk, *projects])
        if managed_chat:
            scope["chat"]["managed"] = True
        # Omit the field entirely for existing, manual-only installations.
        if default_projects:
            scope["chat"]["defaultProjects"] = sorted(set(default_projects))
        template = template.replace('workflow("zstack-research",', 'workflow("' + chat_name(scope) + '",')
    mark = "/* operator binding */ null"
    if template.count(mark) != 1:
        raise ValueError("unexpected workflow template")
    return template.replace(mark, json.dumps(scope, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", action="append", required=True, help="registered local project ID")
    parser.add_argument("--desk", required=True, help="separate empty local project for intake")
    parser.add_argument("--model", required=True)
    parser.add_argument("--effort", required=True)
    parser.add_argument("--runtime-mode", default="approval-required", choices=["approval-required", "auto"])
    parser.add_argument("--out", type=Path, required=True, help="new staging .ts file")
    parser.add_argument("--chat-home", type=Path, help="bind ordinary chat to this local T3 home")
    parser.add_argument("--managed-chat", action="store_true", help="use the enrolled local fleet supervisor")
    parser.add_argument("--default-project", action="append", default=[], metavar="ID",
                        help="enable research by default for this registered chat project (repeatable)")
    args = parser.parse_args()
    code = render(args.project, args.model, args.effort, desk=args.desk,
                  runtime_mode=args.runtime_mode, chat_home=args.chat_home, managed_chat=args.managed_chat,
                  default_projects=args.default_project)
    if args.out.suffix != ".ts":
        parser.error("output must be a .ts file")
    with args.out.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(code)
    if args.chat_home:
        print(re.search(r'workflow\("([^"]+)"', code).group(1))


if __name__ == "__main__":
    main()
