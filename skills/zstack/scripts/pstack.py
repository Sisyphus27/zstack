"""Bind the pinned pstack operator and worker to Codex. Routing stays with the model."""
import json
from pathlib import Path

if __package__:
    from . import upstream
else:
    import upstream

ROOT = Path(__file__).resolve().parents[3] / "zstack/pstack"
MODE = ROOT / "skills/poteto-mode"
DEFAULT = "figure-it-out"

# Exclude Cursor/operator-specific spans between literal upstream anchors.
# Keep upstream numbering so an excerpt can be checked against its original.
OMIT = {
    "authoring-a-skill": [("4. Run **Opening", "When in doubt")],
    "autonomous-run": [("2. Pick the wake", "3. Each iteration"), (", commits if", ", discards"),
                       ("Address broken skills", "Keep the predicate")],
    "bug-fix": [(" Delegate investigation", "\n"), (" Drive a long", " Confirm the surviving"),
                (" Delegate implementation", "\n"), ("5. Stage the commits", "See the **tdd**"),
                ("   This is the canonical", "**Reply:**")],
    "eval": [("4. **Spawn N", "Confirm treatment opened")],
    "feature": [(" Delegate implementation", "\n"), ("3. Write the throughput", "   - **Blocking"),
                ("4. Delegate code-writing", "5. Verify"), ("6. Rebase", "7. If the design"),
                ("8. Run **Opening", "Code-coupled"), (" That owner fans", "\n")],
    "figure-it-out": [("- Decide what fans", "- Write the designed"), ("- Pair delegated", "- A verdict"),
                      (" figure-it-out's work", "\n")],
    "hillclimb": [(" Delegate the attempts.", "** For sustained"), (" that pairs a target", ".\n2."),
                  ("3. Open the decision", "4. Ground each"), ("   - Hand the change", "   - Measure"),
                  ("   - One commit", "6. Push past"), ("8. Run **Opening", "**Reply:**")],
    "investigation": [("2. Throughput checkpoint", "3. Produce"), ("No PR, no babysit", "**Reply:**")],
    "multi-phase-plan": [("3. Write the plan file.", "Each section has"), ("4. Tests alone", "Execution starts")],
    "pause-safely": [(", and cancel", ".\n2."), (" No PR and no push", "\n4."), (" For the compaction", "\n")],
    "perf-issue": [(" Delegate implementation", " Review the diff"), ("5. Cite the measurement", "For sustained")],
    "refactoring": [(" Delegate the mechanical", "\n"), ("8. Rebase", "**Reply:**")],
    "runtime-forensics": [(" Parse large artifacts", "\n"), ("5. Throughput", "**Reply:**")],
    "session-pickup": [(" A local transcript", "\n")],
    "trace-forensics": [(" Parse large artifacts", "\n"), (" Throughput checkpoint", "\n")],
    "visual-parity": [(" Parallelize across", " Shared primitives"), (" `/loop`", "\n"),
                      ("5. Run **Opening", "**Reply:**")],
    "how": [("Spawn one Task", "> You are writing"), ("## 2. Present", "")],
    "arena": [("Open a todolist", "## Phase A:"), ("3. Pick the runners", "4. Give each"),
              (" (a git worktree", ", per the"), ("## Phase B:", "## Phase D:")],
    "swarm": [("3. Pick the worker", "4. Give each"), ("Spawn all N", "Every brief"),
              (" Drop a result", " A gap does")],
    "interrogate": [("## Fan out", "## Verify")],
    "recall": [("Transcripts live", "1. Classify"), ("3. Fan out", "4. Sweep"),
               (" Spawn one investigator", "\n"), (" Take the PRs", "\n")],
    "reflect": [("Read the whole transcript. ", "Look for corrections"), ("Present Accepted", "")],
    "correct": [("## Fix and prove", "")],
    "no-prose": [("## 3. Run a blinded", "")],
    "build-the-lever": [("- Applying this produces", "- Build the smallest")],
    "ketchup": [("## Write the reply", "")],
    "show-me-your-work": [("## The format", "- **ts."), ("An example,", "## Logging"),
                          ("Use the helper", "Log decision points"), ("A run is one agent", "")],
    "automate-me": [("This skill orchestrates", "- Response preferences"),
                    ("### 2. Ask", "### 3. Cluster"), ("### 4. Draft", "## Guardrails"), ("## Evaluation", "")],
}


def methods():
    blobs = json.loads((ROOT / "source.json").read_bytes())["blobs"]
    return {upstream.method_name(Path(rel)): ROOT / rel for rel in blobs if rel.endswith(".md")}


def playbooks(files):
    return {name for name, path in files.items() if path.parent == MODE / "playbooks" or name == DEFAULT}


def controller():
    """Take upstream routing and principles, excluding the author's personal policy."""
    files = methods()
    mode = files["poteto-mode"].read_text(encoding="utf-8")
    principles = mode[mode.index("## Principles\n"):mode.index("## Autonomy\n")].strip()
    routing, titles = mode[mode.index("## Playbooks\n"):].strip().rsplit("\n\n", 1)
    routing = routing.replace("at `playbooks/<title>.md`", "with `guide.py <title>`")
    routes = [t.lower().replace(" ", "-") for t in titles.rstrip(".").split(", ")]
    included = playbooks(files)
    missing = included - set(routes) - {DEFAULT}
    if missing or DEFAULT not in files or not principles:
        raise ValueError(f"请核对 pstack 主控、流程名称与本机适配 {sorted(missing)}")
    available = " · ".join(f"`{name}`" for name in routes if name in included)
    return f"{routing}\n\n本机流程（由 guide.py 打开）\n\n{available}\n\n{principles}"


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
    for start, end in OMIT.get(upstream.method_name(path), ()):
        try:
            i = text.index(start)
            j = text.index(end, i + len(start)) if end else len(text)
        except ValueError as exc:
            raise ValueError(f"上游段落已变，请核对 Codex 适配 {path.name} · {start}") from exc
        text = text[:i] + text[j:]
    if path.parent == MODE / "playbooks":
        text = text.partition("**Reply:**")[0]
    return text.strip()
