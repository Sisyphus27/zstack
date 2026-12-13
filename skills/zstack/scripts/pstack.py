"""Bind the pinned pstack operator and worker to Codex. Routing stays with the model."""
import json
from pathlib import Path
import re

if __package__:
    from . import upstream
else:
    import upstream

ROOT = Path(__file__).resolve().parents[3] / "zstack/pstack"
MODE = ROOT / "skills/poteto-mode"
DEFAULT = "figure-it-out"

# Exclude whole platform steps by Markdown number, keeping the original numbering.
SKIP_STEPS = {
    "authoring-a-skill": (4,), "autonomous-run": (2,), "bug-fix": (6,),
    "eval": (4, 5), "feature": (3, 4, 6, 8), "hillclimb": (8,),
    "investigation": (2,), "multi-phase-plan": (4,), "pause-safely": (3,),
    "perf-issue": (5, 6), "refactoring": (8,), "runtime-forensics": (5,),
    "visual-parity": (5,), "arena": (3, 4), "recall": (3,),
}

# Sections and mixed paragraphs where platform policy and useful guidance coexist.
# A missing anchor should stop installation for review, never silently broaden a task.
CUT = {
    "autonomous-run": [(", commits if", ", discards"), ("Address broken skills", "Keep the predicate")],
    "bug-fix": [(" Drive a long", " Confirm the surviving"), ("5. Stage", "See the **tdd**"),
                ("   This is the canonical", "")],
    "eval": [("6. **Verify manipulation", "Confirm treatment opened")],
    "feature": [(" That owner fans", "")],
    "figure-it-out": [("## Start", "## Phase A"), ("- Decide what fans", "- Write the designed"),
                      ("- Pair delegated", "- A verdict"), (" figure-it-out's work", "\n")],
    "hillclimb": [(" Delegate the attempts.", "** For sustained"), (" that pairs a target", ".\n2."),
                  (" A `decision.tsv`", "\n"), ("   - Hand the change", "   - Measure"),
                  ("   - One commit", "   Each iteration")],
    "investigation": [("No PR, no babysit", "")],
    "multi-phase-plan": [("3. Write the plan file.", "Each section has"), ("5. Hand back", "Execution starts")],
    "pause-safely": [(", and cancel", ".\n2."), (" No PR and no push", "\n"), (" For the compaction", " If a show-me")],
    "session-pickup": [(" A local transcript", " Read the metadata"), (" Parse a long", "\n")],
    "trace-forensics": [(" Throughput checkpoint", "")],
    "visual-parity": [(" Parallelize across", " Shared primitives"), (" `/loop`", "")],
    "architect": [("For a large or contested", "")],
    "how": [("Spawn one Task", "> You are writing"), ("## 2. Present", "")],
    "arena": [("Open a todolist", "## Phase A:"), ("## Phase B:", "## Phase D:")],
    "swarm": [("## Start", "## Phase A:"), ("3. Pick the worker", "4. Give each"),
              ("Spawn all N", "Every brief"), (" Drop a result", " A gap does")],
    "interrogate": [("## Fan out", "## Verify")],
    "blast-radius": [("6. For a big", "## What to hand back")],
    "recall": [("Transcripts live", "1. Classify"), (" Spawn one investigator", "\n"),
               (" When the answer hinges", "\n"), ("- **Threads.", "- **Problems."),
               (" Write the brief through", "")],
    "reflect": [("Read the whole transcript. ", "Look for corrections"), ("Never edit a skill under", "")],
    "correct": [("Then fix the most", "Prove each new check"), (" Run the same command", " Drop a rule once")],
    "no-prose": [("## 3. Run a blinded", "")],
    "build-the-lever": [("- Applying this produces", "- Build the smallest")],
    "ketchup": [("## Write the reply", "")],
    "show-me-your-work": [("An example,", "## Logging"), ("Use the helper", "Log decision points"),
                          ("A run is one agent", "## Rules"), ("## Audit the log", "- Check that every row"),
                          ("## Cross-model", "## Reviewing the trail")],
    "automate-me": [("This skill orchestrates", "## Flow"), ("Look recursively", "Update mode changes"),
                    ("Locate the active", "- Response preferences"), ("### 2. Ask", "### 3. Cluster"),
                    ("### 4. Draft", "### 5. Iterate"), ("### 6. Land", "## Guardrails"), ("## Evaluation", "")],
}


def methods():
    blobs = json.loads((ROOT / "source.json").read_bytes())["blobs"]
    return {upstream.method_name(Path(rel)): ROOT / rel for rel in blobs if rel.endswith(".md")}


def playbooks(files):
    return {name for name, path in files.items() if path.parent == MODE / "playbooks" or name == DEFAULT}


def catalog(files):
    """Use the upstream description for discovery, not a separate routing vocabulary."""
    lines = []
    for name, path in files.items():
        if path.name != "SKILL.md" or path.parent == MODE or path.parent.name.startswith("principle-"):
            continue
        header = path.read_text(encoding="utf-8").split("\n---\n", 1)[0]
        desc = re.search(r"(?m)^description:\s*(.+)$", header)
        if not desc or desc[1] in (">", ">-", "|"):
            raise ValueError(f"请核对 pstack 方法描述 {name}")
        value = json.loads(desc[1]) if desc[1].startswith('"') else desc[1]
        lines.append(f"- `{name}` · {value.split('. ', 1)[0].rstrip('.')}.")
    return "\n".join(lines)


def controller():
    """Take upstream routing and principles, excluding the author's personal policy."""
    files = methods()
    mode = files["poteto-mode"].read_text(encoding="utf-8")
    principles = mode[mode.index("## Principles\n"):mode.index("## Autonomy\n")].strip()
    routing, titles = mode[mode.index("## Playbooks\n"):].strip().rsplit("\n\n", 1)
    routing = routing.split(" Copy its steps")[0].replace("at `playbooks/<title>.md`", "with `guide.py <title>`")
    routes = [t.lower().replace(" ", "-") for t in titles.rstrip(".").split(", ")]
    included = playbooks(files)
    missing = included - set(routes) - {DEFAULT}
    if missing or DEFAULT not in files or not principles:
        raise ValueError(f"请核对 pstack 主控、流程名称与本机适配 {sorted(missing)}")
    available = " · ".join(f"`{name}`" for name in routes if name in included)
    # Keep the cues, not personal defaults for prototypes, tooling or delegation.
    principles = "\n".join(line.partition(". ")[0] + "." if line.startswith((
        "- **Exhaust the Design Space.", "- **Build the Lever.", "- **Guard the Context Window.",
        "- **Never Block on the Human.")) else line for line in principles.splitlines())
    return (f"{routing}\n\n本机流程（由 guide.py 打开）\n\n{available}\n\n"
            f"## 专项方法\n\n下面是上游用途摘要。按目标选用，委派、修改和实验仍需对应授权。\n\n"
            f"{catalog(files)}\n\n{principles}")


def worker():
    """Use upstream's acceptance bar, without its PR, escalation or delegation defaults."""
    text = (MODE / "worker.md").read_text(encoding="utf-8")
    start = text.index("- The bar in your kickoff")
    return text[start:text.index("- Never call a tool", start)].strip()


def read(path):
    if path == MODE / "SKILL.md":
        return controller()
    if path == MODE / "worker.md":
        return worker()
    text = path.read_text(encoding="utf-8").strip()
    if text.startswith("---\n"):
        text = text[text.index("\n---\n") + 5:].strip()
    name = upstream.method_name(path)
    if path.parent == MODE / "playbooks":
        text = text.partition("**Reply:**")[0]
        text = re.sub(r" (?:Delegate (?:investigation|implementation|the mechanical)|Parse large artifacts).*$",
                      "", text, flags=re.M)
    for number in SKIP_STEPS.get(name, ()):
        text, count = re.subn(rf"^{number}\. .*(?:\n[ \t]+.*)*", "", text, flags=re.M)
        if count != 1:
            raise ValueError(f"请核对 pstack 步骤 {name} · {number}")
    for start, end in CUT.get(name, ()):
        try:
            i = text.index(start)
            j = text.index(end, i + len(start)) if end else len(text)
        except ValueError as exc:
            raise ValueError(f"上游段落已变，请核对 Codex 适配 {path.name} · {start}") from exc
        text = text[:i] + text[j:]
    return re.sub(r"\n{3,}", "\n\n", text).strip()
