"""Build disposable, offline inputs for a manual T3 comparison. No model calls."""
import argparse
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests/fixtures/research.json").read_text(encoding="utf-8"))
FOLLOWUP = json.loads((ROOT / "tests/fixtures/research-followup.json").read_text(encoding="utf-8"))
MODES = {"bare": ["--pstack-only"], "legacy": ["--legacy", "--no-provider-repair"], "daily": []}
# Same upstream revision as install.ARIS_BLOBS. Project-only, never global.
AUDIT = {
    "experiment-audit/SKILL.md": "8cea7a1b2a9129eb60b4fbd3fd3ce04155b28630",
    "shared-references/reviewer-backends.md": "424033ab81b144898eec57255db7954df2fc7935",
    "shared-references/reviewer-independence.md": "7f37ea7e63e216392e11cc52a4cccad33862604e",
    "shared-references/experiment-integrity.md": "bc27a74ae7731497c080183cb7bc25c2ba663482",
}


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def prepare(folder, mode, aris, reverse=False, *, cases=CASES):
    """One fresh account. Never use a participant's existing profile or project."""
    import install

    folder.mkdir()
    home = folder / "home"
    script = ROOT / "install.py"
    if mode == "daily":
        # Other groups must not be able to inspect the candidate's rules.
        script = folder / "bin/install.py"
        put(script, (ROOT / "install.py").read_bytes())
        shutil.copytree(ROOT / "vendor/pstack", script.parent / "vendor/pstack")
    subprocess.run([sys.executable, "-I", "-S", "-B", script, "--home", home, *MODES[mode]],
                   cwd=folder, check=True, stdout=subprocess.DEVNULL)
    if mode == "bare":
        put(home / ".gemini/GEMINI.md", "")

    def original(rel, pin):
        data = (aris / rel).read_bytes().replace(b"\r\n", b"\n")
        return install.verified(rel, data, pin)

    for rel, pin in install.ARIS_BLOBS.items():
        put(folder / "library" / rel, original(rel, pin))
    put(home / ".aris/repo", str(folder / "library") + "\n")
    order = list(cases)
    if reverse:
        order.reverse()
    questions = []
    for number in order:
        case = cases[number]
        if len(number) != 2 or not number.isdecimal():
            raise ValueError("题号应为两位数字")
        project = home / "work" / number
        if number in ("06", "09", "10"):
            for rel, pin in AUDIT.items():
                put(project / ".agents/skills" / rel, original("skills/skills-codex/" + rel, pin))
        for name, content in case["files"].items():
            if Path(name).anchor or ".." in Path(name).parts:
                raise ValueError("资料路径必须位于题目目录内")
            put(project / name, content)
        questions.append(f"{number}　{case['ask']}")
    put(folder / "questions.txt", "\n".join(questions) + "\n")


def blind(sheets, seed, *, cases=CASES):
    """Rotate the three answers separately per question. Keep the key with the operator."""
    if len(sheets) != 3:
        raise ValueError("需要同一轮的三份答卷")
    for sheet in sheets:
        if (not isinstance(sheet, dict) or set(sheet) != set(cases)
                or any(x is not None and (not isinstance(x, str) or not x.strip()) for x in sheet.values())):
            raise ValueError("题号不齐或答复无效。核实缺答后用 JSON null 登记，不从其他轮补齐")
    rng = random.Random(seed)
    key, packs = {}, [{}, {}]
    for number, case in cases.items():
        order = rng.sample(range(3), 3)
        key[number] = order
        for pack, indices in zip(packs, (order, reversed(order))):
            pack[number] = {"ask": case["ask"], "answers": [sheets[i][number] for i in indices]}
    return key, packs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    tasks = parser.add_mutually_exclusive_group(required=True)
    tasks.add_argument("--prepare", type=Path, metavar="ARIS")
    tasks.add_argument("--blind", type=Path, nargs=3, metavar="SHEET")
    parser.add_argument("--follow-up", action="store_true", help="另测审计及因果判断的四道变体")
    args = parser.parse_args()
    cases = CASES | FOLLOWUP if args.follow_up else CASES
    rng = random.SystemRandom()
    if args.prepare:
        sys.path.insert(0, str(ROOT))
        parent = Path(tempfile.mkdtemp(prefix="trial-")).resolve()
        print(parent, flush=True)
        for reverse in (False, True):
            for mode in rng.sample(list(MODES), 3):
                folder = parent / f"{rng.getrandbits(64):016x}"
                prepare(folder, mode, args.prepare.resolve(), reverse, cases=cases)
                print(1 + reverse, mode, folder)
    else:
        if any(p.samefile(q) for i, p in enumerate(args.blind) for q in args.blind[:i]):
            parser.error("不能重复使用同一份答卷")
        key, packs = blind([path_data(p) for p in args.blind], rng.getrandbits(64), cases=cases)
        parent = Path(tempfile.mkdtemp(prefix="trial-")).resolve()
        for i, pack in enumerate(packs):
            put(parent / str(i) / "answers.json", json.dumps(pack, ensure_ascii=False, indent=2))
        print(parent, json.dumps(key))


def path_data(path):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("重复题号")
        return data

    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


if __name__ == "__main__":
    main()
