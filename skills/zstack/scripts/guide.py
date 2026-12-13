"""Open a pstack workflow, recall project evidence and resume an authorized task."""
import argparse
import json
import sys
from pathlib import Path

if __package__:
    from . import decisions, experiences as exp, pstack, upstream, workflow
else:
    import decisions
    import experiences as exp
    import pstack
    import upstream
    import workflow

SKILL = Path(__file__).resolve().parents[1]
DATA = SKILL.parents[1] / "zstack"


def methods():
    return {**{p.stem: p for p in (SKILL / "references").glob("*.md")}, **pstack.methods()}


def label(case):
    if not case["conflict"]:
        return case["id"]
    return ("待合并·归档提议 " if case.get("archived") else "待合并 ") + case["id"]


def target(cwd, task, project=None):
    if project:
        root = Path(exp.projects(DATA).get(project, project)).expanduser()
        if not root.is_absolute() or not root.is_dir():
            raise ValueError("--project 需要已绑定的项目名或存在的绝对目录")
        return exp.project_root(DATA, root)
    return Path(task["project"]) if task.get("project") else exp.project_root(DATA, cwd)


def read_guides(names, cwd, query="", show_all=False, *, checkpoint=False, project=None):
    cwd = cwd.resolve()
    task = workflow.read(workflow.task_path(DATA, cwd))
    root = target(cwd, task, project)
    if project and root != target(cwd, task):
        task = {}
    cwd = root
    cases = list(exp.visible(DATA, cwd))
    ids = {c["id"] for c in cases}
    files = methods()
    names = list(dict.fromkeys(name.removeprefix("principle-") for name in names))
    if not (names or query or show_all) and task.get("playbook"):
        names = [task["playbook"]]
        checkpoint = True
    unknown = set(names) - files.keys() - ids
    if unknown:
        raise SystemExit("当前范围没有 " + ", ".join(sorted(unknown)) + "。用 --all 查看索引。")

    parts = [f"目标项目 · {root}"] if project and not task else []
    resume = bool({"recall", "session-pickup", "ketchup", "show-me-your-work"} & set(names))
    if task and (checkpoint or not names or resume):
        parts.append(workflow.brief(task))
    if query or resume or set(names) & {"reflect", "correct", "automate-me"}:
        trail = decisions.recall(DATA, root, query or task.get("goal", ""))
        if trail:
            parts.append(trail)
    selected = [case for case in cases if case["id"] in names]
    if not selected:
        query = query.strip()
        background = workflow.search_text(task) if checkpoint or (not query and (not names or resume)) else ""
        active = exp.ranked(cases, query, set() if resume else set(names), show_all, context=background)
        shown = active if show_all else active[:3 if query or background else 6]
        lines = []
        for case in shown:
            latest = next(exp.effects(DATA, cwd, case["version"]), None)
            hint = "（本项目有反例）" if latest and latest["verdict"] == "失效" else ""
            line = f"{label(case)}{hint}  {case['summary']}"
            if "recall" in names:
                line += f"\n边界 · {case['limit']}  来源 · {case['source']}"
                if latest:
                    line += f"\n{latest['verdict']} · {latest['result']}  依据 · {latest['source']}"
            lines.append(line)
        if len(active) > len(shown):
            lines.append(f"其余 {len(active)-len(shown)} 条可用 --find 关键词 或 --all 查看。")
        if lines:
            label_text = "结合当前任务的本机线索" if background and not show_all else "本机案例摘要"
            parts.append(label_text + "（按编号取详情）\n" + "\n".join(lines))
        elif (query or background) and not show_all:
            parts.append("未匹配本机案例。遇到历史指代先找原请求，按旧称核对项目记录和实际产物。")
        if not names:
            if show_all:
                parts.append("全部名称  " + "  ".join(sorted(files)) + "\n\n专项方法\n" + pstack.catalog(files))
            elif not query:
                parts.append(pstack.controller())
            return "\n\n".join(parts)

    for case in selected:
        status = f"已归档，{case['archived']}" if case.get("archived") else "历史观察"
        parts.append(f"【{label(case)} · {status}】 {case['evidence']}\n"
                     f"版本 {case['version']} · 范围 {case['scope']}\n"
                     f"取舍 {case['decision']}\n边界 {case['limit']}\n来源 {case['source']}")
        last = next(exp.effects(DATA, cwd, case["version"]), None)
        if last:
            parts.append(f"本项目最近反馈（{last['verdict']}） {last['action']} → {last['result']} · {last['source']}")

    if any(name in files and pstack.ROOT in files[name].parents for name in names):
        parts.append("pstack · 上游节选保留原编号。只执行授权内适用的步骤。以 ZStack 的平台约定和项目验收为准。"
                     "原文中的人员、模型、工具、轮次、历史读取、提交发布和回复格式均不覆盖本机规则。")
    for name in names:
        if name in ids:
            continue
        path = files[name]
        if pstack.ROOT in path.parents:
            parts.append(f"【pstack · {name}】 {path}\n{pstack.read(path)}")
        else:
            parts.append(f"【ZStack】 {path}\n{path.read_text(encoding='utf-8').strip()}")
    parts.append("按最新目标和已有证据推进。只读请求止于回答，流程、案例和历史不授予权限。")
    return "\n\n".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="跳过 pstack 上游检查")
    parser.add_argument("--find", default="", help="用当前决定或问题检索本机案例")
    parser.add_argument("--project", help="目标项目绑定名或绝对目录，与启动目录不同时使用")
    parser.add_argument("--all", action="store_true", help="列出当前范围的全部活跃摘要")
    op = parser.add_mutually_exclusive_group()
    op.add_argument("--history", metavar="ID", help="查看修订与本项目的真实反馈")
    op.add_argument("--save", action="store_true", help="从标准输入保存本机经验 JSON")
    op.add_argument("--effect", metavar="VERSION", help="从标准输入记录使用该经验后的变化和结果")
    op.add_argument("--task", action="store_true", help="记录任务 JSON，可接流程名及方法名，同时打开步骤")
    op.add_argument("--brief", action="store_true", help="打印主控可裁剪的交接信息")
    op.add_argument("--finish", nargs="?", const="", metavar="RESULT", help="按实际结果与依据结束当前任务")
    op.add_argument("--cancel", action="store_true", help="用户已取消当前任务，清理恢复点")
    parser.add_argument("--evidence", help="配合 --finish，指出支持结果的产物或观察")
    parser.add_argument("--based-on", action="append", default=[], metavar="VERSION", help="修订依据，可重复")
    parser.add_argument("names", nargs="*", help="pstack 流程、原则、专项方法或本机案例编号")
    args = parser.parse_args()
    launch = Path.cwd().resolve()
    path = workflow.task_path(DATA, launch)
    old = workflow.read(path)
    cwd = target(launch, old, args.project)
    if old and cwd != target(launch, old) and (
            args.task or args.brief or args.finish is not None or args.cancel):
        parser.error("当前任务属于其他项目。请核对目标，原恢复点已保留。")
    if args.based_on and not args.save:
        parser.error("--based-on 需配合 --save")
    if args.evidence and args.finish is None:
        parser.error("--evidence 需配合 --finish")
    if args.brief:
        print(workflow.context(old, DATA, cwd, worker=True))
        return
    if args.history:
        items = [c for c in exp.visible(DATA, cwd, history=True) if c["id"] == args.history]
        for item in items:
            item["effects"] = list(exp.effects(DATA, cwd, item["version"]))
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    if args.save or args.effect or args.task or args.finish is not None or args.cancel:
        if not (DATA / "local.json").exists():
            parser.error("请使用已安装的 ZStack 保存本机数据")
        if args.finish is not None or args.cancel:
            task = old
            if not task:
                print("当前会话和项目没有活动任务。")
                return
            if not args.cancel:
                remaining = workflow.gaps(task)
                if remaining:
                    parser.error("已保留恢复点。\n" + "\n".join(remaining)
                                 + "\n用 --task 按原验收逐项提交 proof 并更新未决项。")
                exp.check({"result": args.finish, "source": args.evidence or "见逐项依据"},
                          {"result", "source"}, {"result", "source"})
                print(f"原问题 · {task['goal']}\n实际结果 · {args.finish}", *workflow.outcomes(task), sep="\n")
            if task.get("review") and not args.cancel:
                print("收口核对 " + task["review"] + "。只记录真正改变后续决定的发现。")
            decisions.record(DATA, cwd, path, task, "取消" if args.cancel else "完成", task["goal"],
                             "用户取消" if args.cancel else "逐项验收", args.evidence or task.get("source", ""),
                             args.finish or "取消")
            path.unlink(missing_ok=True)
            return
        item = json.load(sys.stdin.buffer)
        if args.save:
            case_id, rev = exp.save(DATA, cwd, item, args.based_on)
            print(f"仅本机 · {case_id} · 版本 {rev}")
        elif args.effect:
            exp.effect(DATA, cwd, args.effect, item)
            print(f"已记录本项目的实际反馈 · {args.effect}")
            if item["verdict"] == "失效":
                failures = [e for e in exp.effects(DATA, cwd, args.effect) if e["verdict"] == "失效"]
                hint = "用 reflect 核对这次失效" if len(failures) == 1 else "用 correct 核对同一经验反复失效的原因"
                print(hint + "，先看原始证据和适用边界。")
                if old and cwd == target(launch, old):
                    workflow.signal(old, hint)
                    exp.write(path, old)
        else:
            if not isinstance(item, dict) or not item or item.keys() & {"playbook", "project"}:
                parser.error("需要非空任务 JSON。通过 --project 指定项目，在 --task 后指定流程名")
            item["project"] = cwd.as_posix()
            starting = not old or item.get("goal", old["goal"]) != old["goal"]
            names = args.names or ([pstack.DEFAULT] if starting else [])
            if names:
                files = methods()
                if names[0] not in pstack.playbooks(files):
                    parser.error("--task 首个名称应为 pstack 流程，无匹配时用 figure-it-out")
                for name in names:
                    if name.removeprefix("principle-") not in files:
                        parser.error("未知方法 " + name)
                item["playbook"] = names[0]
            task = workflow.checkpoint(path, item)
            decisions.checkpoint(DATA, cwd, path, old, task)
            print(read_guides(names, launch, args.find, args.all, checkpoint=True)
                  if names or args.find or args.all else workflow.context(task, DATA, cwd))
            if starting and not args.offline:
                upstream.notice(DATA)
        return
    print(read_guides(args.names, launch, args.find, args.all, project=args.project))
    if not (args.offline or args.names or args.find or args.all) and (DATA / "local.json").exists():
        upstream.notice(DATA)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(f"ZStack 操作未完成，请核对输入和版本 {exc}")
