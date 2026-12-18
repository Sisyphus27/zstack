import base64
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import install
import scenarios

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor/pstack"


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "测试 home"
        self.codex = self.home / ".codex"
        self.gemini = self.home / ".gemini"

    def install(self, *args, root=ROOT, success=True):
        command = [sys.executable, "-B", root / "install.py", "--home", self.home, *args]
        run = subprocess.run(command, capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode == 0, success, run.stderr or run.stdout)
        return run.stdout if success else run.stderr

    def test_clean_install_matches_manifest(self):
        preview = self.install("--dry-run")
        self.assertFalse(self.home.exists())
        self.install()
        planned = {line.removeprefix("写入 ") for line in preview.splitlines() if line.startswith("写入 ")}
        self.assertEqual(planned, {str(p) for p in self.home.rglob("*") if p.is_file()})
        dest = self.home / ".pstack"
        self.assertEqual((dest / "source.json").read_bytes(), (VENDOR / "source.json").read_bytes())
        blobs = json.loads((dest / "source.json").read_bytes())["blobs"]
        actual = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
        self.assertEqual(actual, set(blobs) | {"source.json"})
        self.assertFalse(any(p.startswith("skills/poteto-help/") for p in blobs))
        self.assertNotIn("skills/poteto-mode/playbooks/autonomous-run.md", blobs)
        for name, sha in blobs.items():
            data = (dest / name).read_bytes()
            digest = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
            self.assertEqual(digest, sha, name)
        self.assertFalse((self.codex / "hooks.json").exists())
        self.assertFalse((self.home / ".t3").exists())
        self.assertEqual(preview.count("literature-access.md"), 1)
        self.assertFalse((self.codex / "docs").exists())
        before = scenarios.snapshot(self.home)
        self.assertIn("写入 0 个文件", self.install())
        self.assertEqual(scenarios.snapshot(self.home), before)
        for path in ("skills/zstack", "trigger.md", "zstack"):
            self.assertFalse((ROOT / path).exists(), path)

    def test_manual_shortcuts_on_both_clients(self):
        names = {"reflect", "correct", "no-prose", "sharpen", "reframe", "interrogate",
                 "in-your-own-words", "ketchup", "bro", "automate-me", "arena",
                 "create-verification-skill", "maintain-verification-skill"}
        self.install()
        for skills in (self.codex / "skills", self.gemini / "config/skills"):
            self.assertEqual({p.name for p in skills.iterdir()}, names | {"z-mode"})
            for name in sorted(names):
                with self.subTest(client=skills, name=name):
                    entry = skills / name / "SKILL.md"
                    text = entry.read_text(encoding="utf-8")
                    original = self.home / ".pstack/skills" / name / "SKILL.md"
                    self.assertTrue(text.startswith(f"---\nname: {name}\ndescription: "))
                    self.assertTrue(original.is_file())
                    if skills == self.codex / "skills":
                        self.assertNotIn("disable-model-invocation:", text)
                    else:
                        self.assertIn("disable-model-invocation: true\n---", text)
                    self.assertNotIn("disable-slash-command: true", text)
                    self.assertIn("\n---\n<!-- z-mode:shortcut -->", text)
                    self.assertIn("(../z-mode/harness-t3.md)", text)
                    self.assertIn("(../z-mode/overlay.md)", text)
                    self.assertIn(f"`{original.as_posix()}`", text)
                    self.assertNotIn("<PSTACK_DIR>", text)
                    self.assertNotIn("Ex_TAMP", text)
                    policy = entry.parent / "agents/openai.yaml"
                    if skills == self.codex / "skills":
                        self.assertEqual(policy.read_bytes(), b"policy:\n  allow_implicit_invocation: false\n")
                    else:
                        self.assertFalse(policy.exists())
        self.assertIn("写入 0 个文件", self.install())

    def test_external_skill_skips_only_that_client(self):
        bro = self.codex / "skills/bro/SKILL.md"
        bro.parent.mkdir(parents=True)
        bro.write_bytes(b"external skill")
        for output in (self.install("--dry-run"), self.install()):
            self.assertIn(f"跳过同名外部技能 {bro}", output)
        for name, content in (("bro", b"external skill"), ("z-mode", b"name: z-mode"),
                              ("poteto-mode", b"name: poteto-mode"), ("grill-me", None)):
            with self.subTest(name=name):
                rules = (self.codex / "AGENTS.md").read_text(encoding="utf-8")
                routes = re.findall(r"`([^`]+/<name>/SKILL\.md)`", rules)
                resolved = next((p.read_bytes() for route in routes
                                 if (p := Path(route.replace("<name>", name))).is_file()), None)
                if content is None:
                    self.assertIsNone(resolved)
                    self.assertIn("未安装", rules)
                else:
                    self.assertIn(content, resolved)
        self.assertEqual(bro.read_bytes(), b"external skill")
        self.assertFalse((bro.parent / "agents/openai.yaml").exists())
        self.assertTrue((self.gemini / "config/skills/bro/SKILL.md").is_file())
        self.assertIn("写入 0 个文件", self.install())

    def test_both_clients_load_the_worker_and_overlay(self):
        self.install()
        mode = self.home / ".pstack/skills/poteto-mode"
        codex_zmode = (self.codex / "skills/z-mode").as_posix()
        gemini_zmode = (self.gemini / "config/skills/z-mode").as_posix()
        self.assertTrue((mode / "worker.md").is_file())
        for skills in (self.codex / "skills", self.gemini / "config/skills"):
            folder = skills / "z-mode"
            entry = (folder / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn(f"{mode.as_posix()}/SKILL.md", entry)
            self.assertIn("(overlay.md)", entry)
            host = (folder / "harness-t3.md").read_text(encoding="utf-8")
            for marker in ("<PSTACK_DIR>", "<CODEX_ZMODE_DIR>", "<GEMINI_ZMODE_DIR>", "<ZMODE_DIR>"):
                self.assertNotIn(marker, host)
            kickoff = host.split("```text\n")[1].split("```")[0].splitlines()
            self.assertEqual(kickoff[0], f"Read {mode.as_posix()}/worker.md before anything else.")
            self.assertNotIn("z-mode/worker.md", "\n".join(kickoff))
            self.assertIn(f"{codex_zmode}/overlay.md", kickoff[1])
            self.assertIn(f"{codex_zmode}/harness-t3.md", kickoff[1])
            self.assertIn(f"{gemini_zmode}/overlay.md", kickoff[1])
            self.assertIn(f"{gemini_zmode}/harness-t3.md", kickoff[1])
            self.assertEqual([s.split()[0] for s in kickoff[-3:]], ["PERSIST", "STOP-WHEN", "STOP"])

    def test_upstream_index_and_local_exceptions(self):
        mode = VENDOR / "skills/poteto-mode"
        originals = {p.stem: p.read_bytes() for p in (mode / "playbooks").glob("*.md")}
        index = (mode / "SKILL.md").read_text(encoding="utf-8").strip().splitlines()[-1]
        names = index.lower().rstrip(".").replace(", ", ",").replace(" ", "-").split(",")
        skipped = {"babysit", "shipping", "autonomous-run", "autopilot-full", "autopilot-stack", "worktree-cleanup"}
        self.assertEqual(len(names), 22)
        self.assertEqual(set(names) - set(originals), skipped | {"opening-a-pr"})
        self.assertEqual(len(originals), 15)
        self.assertEqual(len(list((VENDOR / "skills").glob("principle-*/SKILL.md"))), 24)
        calls = {name for name, data in originals.items() if b"Run **Opening a PR**" in data}
        self.assertEqual(calls, {"authoring-a-skill", "bug-fix", "feature", "hillclimb",
                                 "perf-issue", "refactoring", "visual-parity"})

    def test_rule_budget(self):
        names = ("SKILL.md", "harness-t3.md", "overlay.md", "aris.md")
        total = sum((ROOT / "skills/z-mode" / name).stat().st_size for name in names)
        self.assertLessEqual(total, 12_288)

    def test_preserves_other_rules_links_hooks_and_data(self):
        self.codex.mkdir(parents=True)
        self.gemini.mkdir()
        agents, gemini = self.codex / "AGENTS.md", self.gemini / "GEMINI.md"
        agents.write_bytes("保留前文\r\n- **z-mode。** 旧入口\r\n保留后文\r\n".encode())
        gemini.write_bytes(b"# Rules\r\nKeep this line")
        alias = self.home / "hardlink.md"
        os.link(gemini, alias)
        hooks = self.codex / "hooks.json"
        hooks.write_bytes(b'{"command":"--zstack-v7"}')
        data = self.codex / "zstack"
        data.mkdir()
        self.install("--dry-run")
        self.assertIn("旧入口", agents.read_text(encoding="utf-8"))
        self.install()
        self.assertIn("写入 0 个文件", self.install())
        self.assertTrue(data.is_dir())
        self.assertEqual(hooks.read_bytes(), b'{"command":"--zstack-v7"}')
        self.assertTrue(alias.samefile(gemini))
        self.assertTrue(alias.read_bytes().startswith("# Rules\r\n- **z-mode。**".encode()))
        self.assertTrue(alias.read_bytes().endswith(b"\r\nKeep this line"))
        self.assertTrue(agents.read_bytes().startswith("保留前文\r\n".encode()))
        self.assertTrue(agents.read_bytes().endswith("保留后文\r\n".encode()))
        for path, folder in [(agents, self.codex / "skills"), (gemini, self.gemini / "config/skills")]:
            rules = path.read_text(encoding="utf-8")
            self.assertEqual(rules.count((folder / "z-mode/SKILL.md").as_posix()), 1)
            routes = re.findall(r"`([^`]+/<name>/SKILL\.md)`", rules)
            self.assertEqual(routes, [f"{folder.as_posix()}/<name>/SKILL.md",
                                      f"{self.home.as_posix()}/.pstack/skills/<name>/SKILL.md"])

    def test_retires_only_managed_skills_without_extra_files(self):
        codex, gemini = self.codex / "skills", self.gemini / "config/skills"
        marker = install.SHORTCUT_MARKER.encode()
        preserved = {"architecture-checkpoint/SKILL.md": b"independent skill",
                     "architecture-checkpoint/notes.txt": b"local notes",
                     "research-dialogue/SKILL.md": marker,
                     "research-dialogue/notes.txt": b"notes next to old managed skill"}
        for skills in (codex, gemini):
            for name, content in preserved.items():
                path = skills / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
        old = gemini / "codex-orchestration"
        old.mkdir()
        (old / "SKILL.md").write_bytes(marker)
        alias = codex / old.name
        install.link_directory(alias, old)

        preview = self.install("--dry-run")
        self.assertTrue(alias.samefile(old))
        for path in (alias, old):
            self.assertIn(f"计划移除 {path}", preview)
        installed = self.install()
        for skills in (codex, gemini):
            self.assertFalse(os.path.lexists(skills / old.name))
            for name, content in preserved.items():
                self.assertEqual((skills / name).read_bytes(), content)
                self.assertIn(str((skills / name).parent), installed)
        self.assertIn("写入 0 个文件", self.install())

    def test_provider_preview_merges_unique_skills_and_preserves_conflicts(self):
        providers = self.home / ".t3/userdata/providers/antigravity"
        shared, conflict = providers / "shared", providers / "special"
        global_rule = self.gemini / "GEMINI.md"
        global_skills = self.gemini / "config/skills"
        global_bro = global_skills / "bro/SKILL.md"
        shared_bro = shared / "config/skills/bro/SKILL.md"
        local_bro = conflict / "config/skills/bro/SKILL.md"
        unique = Path("config/skills/t3-keep/SKILL.md")
        preserved = {
            conflict / "GEMINI.md": b"special rules",
            local_bro: b"provider bro",
            conflict / "config/skills/private/SKILL.md": b"remain local",
            shared / "antigravity-acp/state.json": b'{"active":true}',
        }
        original = {
            **preserved, global_rule: b"common rules", shared / "GEMINI.md": b"common rules",
            global_bro: b"shared bro", shared_bro: b"shared bro", shared / unique: b"custom",
        }
        for path, content in original.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        before = scenarios.snapshot(self.home)
        preview = self.install("--dry-run")
        self.assertEqual(scenarios.snapshot(self.home), before)
        self.assertIn(f"计划合并 provider 技能 {(shared / unique).parent} -> {(self.gemini / unique).parent}", preview)
        for path in (conflict / "GEMINI.md", local_bro.parent, conflict / "config/skills/private"):
            self.assertIn(str(path), preview)
        for path in (shared / "GEMINI.md", shared / "config/skills"):
            self.assertIn(f"计划链接 {path}", preview)
        self.install()
        self.assertTrue((shared / "GEMINI.md").samefile(global_rule))
        self.assertTrue((shared / "config/skills").samefile(global_skills))
        self.assertEqual((self.gemini / unique).read_bytes(), b"custom")
        self.assertFalse((global_skills / "private").exists())
        self.assertEqual(global_bro.read_bytes(), b"shared bro")
        for path, content in preserved.items():
            self.assertEqual(path.read_bytes(), content)
        again = self.install()
        self.assertIn("写入 0 个文件", again)
        self.assertNotIn("链接 " + str(shared), again)

    def test_provider_links_missing_targets_and_empty_copies(self):
        providers = self.home / ".t3/userdata/providers/antigravity"
        missing, empty = providers / "missing", providers / "empty"
        missing.mkdir(parents=True)
        (empty / "config/skills").mkdir(parents=True)
        (empty / "GEMINI.md").touch()
        self.install()
        for provider in (empty, missing):
            for relative in ("GEMINI.md", "config/skills"):
                self.assertTrue((provider / relative).samefile(self.gemini / relative))
        self.assertIn("写入 0 个文件", self.install())

    def test_provider_directory_links_are_compared_and_preserved(self):
        providers = self.home / ".t3/userdata/providers/antigravity"
        global_skills = self.gemini / "config/skills"
        conflict = providers / "conflict/config/skills"
        unique = providers / "unique/config/skills"
        targets = [self.home / name for name in ("global-scripts", "provider-scripts")]
        for target in targets:
            target.mkdir(parents=True)
            (target / "run.py").write_bytes(b"pass\n")

        kinds = ("symlink", "junction") if os.name == "nt" else ("symlink",)
        for kind in kinds:
            for skill, target in ((global_skills / kind, targets[0]), (conflict / kind, targets[1]),
                                  (unique / f"custom-{kind}", targets[1])):
                skill.mkdir(parents=True)
                (skill / "SKILL.md").write_bytes(b"same skill")
                link = skill / "scripts"
                if kind == "junction":
                    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                   check=True, capture_output=True)
                else:
                    install.link_directory(link, target)

        for output in (self.install("--dry-run"), self.install()):
            for kind in kinds:
                self.assertIn(f"跳过链接，保留 provider 技能冲突 {conflict / kind}", output)
        self.assertFalse(install.is_link(conflict))
        self.assertTrue(unique.samefile(global_skills))
        for kind in kinds:
            local = conflict / kind
            self.assertTrue((local / "scripts").samefile(targets[1]))
            self.assertTrue((global_skills / kind / "scripts").samefile(targets[0]))
            self.assertEqual(install.skill_contents(local)[Path("scripts/run.py")], b"pass\n")
            merged = global_skills / f"custom-{kind}/scripts"
            self.assertTrue(install.is_link(merged))
            self.assertEqual(os.readlink(merged), os.readlink(unique.with_name("skills.bak") / f"custom-{kind}/scripts"))
            self.assertTrue(merged.samefile(targets[1]))

    @unittest.skipUnless(os.name == "nt", "Windows 路径大小写语义")
    def test_provider_skill_conflicts_with_case_variant_of_scheduled_skill(self):
        skills = self.home / ".t3/userdata/providers/antigravity/provider/config/skills"
        bro = skills / "Bro/SKILL.md"
        bro.parent.mkdir(parents=True)
        bro.write_bytes(b"provider bro")
        global_bro = self.gemini / "config/skills/bro/SKILL.md"
        conflict = f"跳过链接，保留 provider 技能冲突 {bro.parent}"

        self.assertIn(conflict, self.install("--dry-run"))
        self.assertFalse(global_bro.exists())
        self.assertIn(conflict, self.install())
        self.assertFalse(install.is_link(skills))
        self.assertEqual(bro.read_bytes(), b"provider bro")
        self.assertIn(install.SHORTCUT_MARKER.encode(), global_bro.read_bytes())

    def test_duplicate_marker_on_second_client_prevents_all_writes(self):
        self.gemini.mkdir(parents=True)
        config = self.gemini / "GEMINI.md"
        original = "\ufeff- **z-mode。** 一\n- **z-mode。** 二".encode()
        config.write_bytes(original)
        for args in (["--dry-run"], []):
            self.assertIn("重复", self.install(*args, success=False))
            self.assertEqual(config.read_bytes(), original)
            self.assertFalse(self.codex.exists())
            self.assertFalse((self.home / ".pstack").exists())

    def test_prune_only_unmodified_retired_blobs(self):
        root = self.home / ".pstack"
        folder = root / "skills/poteto-help"
        folder.mkdir(parents=True)
        files = [folder / name for name in ("SKILL.md", "notes.md", "extra.md")]
        for p in files:
            p.write_bytes(b"prior")
        old = {p.relative_to(root).as_posix(): install.blob_id(b"prior") for p in files[:2]}
        (root / "source.json").write_bytes(json.dumps({"blobs": old}).encode())
        files[1].write_bytes(b"edited")
        self.install("--dry-run")
        self.assertTrue(files[0].exists())
        self.install()
        self.assertFalse(files[0].exists())
        self.assertEqual(files[1].read_bytes(), b"edited")
        self.assertEqual(files[2].read_bytes(), b"prior")

    def test_reinstall_repairs_drift(self):
        self.install()
        paths = [p for p in self.home.rglob("*") if p.is_file() and "skills" in p.parts]
        expected = {p: p.read_bytes() for p in paths}
        for p in paths:
            p.write_bytes(expected[p] + b"drift")
        self.install()
        for p, data in expected.items():
            self.assertEqual(p.read_bytes(), data, p)

    def copy_checkout(self):
        repo = self.home.parent / "checkout"
        shutil.copytree(VENDOR, repo / "vendor/pstack")
        shutil.copytree(ROOT / "skills", repo / "skills")
        shutil.copy2(ROOT / "install.py", repo)
        return repo

    def test_corrupt_blob_and_missing_originals_prevent_writes(self):
        repo = self.copy_checkout()
        manifest = repo / "vendor/pstack/source.json"
        pin = json.loads(manifest.read_bytes())
        for name in ("skills/bro/SKILL.md", "skills/poteto-mode/playbooks/hillclimb.md",
                     "skills/principle-sequence-verifiable-units/SKILL.md", "skills/poteto-mode/worker.md"):
            with self.subTest(name=name):
                path = manifest.parent / name
                path.unlink()
                sha = pin["blobs"].pop(name)
                manifest.write_bytes(json.dumps(pin).encode())
                self.assertIn(Path(name).stem, self.install(root=repo, success=False))
                self.assertFalse(self.home.exists())
                shutil.copy2(VENDOR / name, path)
                pin["blobs"][name] = sha
        manifest.write_bytes(json.dumps(pin).encode())
        path.write_bytes(b"changed")
        self.assertIn("SHA1", self.install(root=repo, success=False))
        self.assertFalse(self.home.exists())

    def test_broken_mapping_prevents_writes(self):
        repo = self.copy_checkout()
        host = repo / "skills/z-mode/harness-t3.md"
        content = host.read_text(encoding="utf-8")
        for token in ("## Delegation", "## Local finish", "Opening a PR", "autonomous-run",
                      "typescript-best-practices", "<CODEX_ZMODE_DIR>/overlay.md", "<GEMINI_ZMODE_DIR>/overlay.md",
                      "worker.md before", "PERSIST ", "STOP-WHEN ", "STOP "):
            with self.subTest(token=token):
                host.write_bytes(content.replace(token, "missing").encode())
                self.install(root=repo, success=False)
                self.assertFalse(self.home.exists())
        for bad_line in (
            content.replace("<PSTACK_DIR>/skills/poteto-mode/worker.md", "<CODEX_ZMODE_DIR>/worker.md"),
            content.replace("<CODEX_ZMODE_DIR>/overlay.md", "<GEMINI_ZMODE_DIR>/overlay.md"),
        ):
            host.write_bytes(bad_line.encode())
            self.install(root=repo, success=False)
            self.assertFalse(self.home.exists())
        host.write_bytes(content.encode() + b"\n[missing](./missing.py)\n")
        self.assertIn("missing.py", self.install(root=repo, success=False))
        self.assertFalse(self.home.exists())
        host.write_bytes(content.encode())
        (host.parent / "overlay.md").unlink()
        self.assertIn("overlay.md", self.install(root=repo, success=False))
        self.assertFalse(self.home.exists())

    def test_routes_allow_prose_edits_tail_blanks_and_optional_originals(self):
        repo = self.copy_checkout()
        folder = repo / "skills/z-mode"
        host = folder / "harness-t3.md"
        body = host.read_text(encoding="utf-8").replace("可按实际状态简短提醒新开会话", "可根据进展提醒另开会话")
        host.write_bytes((body + "\n").encode())
        overlay = folder / "overlay.md"
        body = overlay.read_text(encoding="utf-8").replace("证据充分即交付", "证据齐备就交付")
        overlay.write_bytes(body.replace("\n\n## 科研对照", "\n## 科研对照").encode())
        vendor = repo / "vendor/pstack"
        manifest = vendor / "source.json"
        pin = json.loads(manifest.read_bytes())
        worker = "skills/poteto-mode/worker.md"
        optional = "optional.md"
        for name, content in ((worker, (vendor / worker).read_bytes() + b"\n\n"),
                              (optional, b"# Supplementary reference\n")):
            (vendor / name).write_bytes(content)
            pin["blobs"][name] = install.blob_id(content)
        manifest.write_bytes(json.dumps(pin).encode())
        self.install(root=repo)
        self.assertEqual((self.home / ".pstack" / optional).read_bytes(), b"# Supplementary reference\n")
        self.assertIn("写入 0 个文件", self.install(root=repo))

    def test_routes_allow_prose_containing_previously_reserved_words(self):
        _, originals = install.local_files()
        sources = {name: (install.SKILL / name).read_bytes()
                   for name in ("SKILL.md", "harness-t3.md", "overlay.md", "aris.md", "aris_check.py")}
        sources["overlay.md"] += "\n不凭先前诊断复用执行者。\n".encode()
        install.check_routes(sources, originals)

    def test_unknown_directory_placeholder_blocks_install(self):
        repo = self.copy_checkout()
        doc = repo / "skills/z-mode/aris.md"
        doc.write_bytes(doc.read_bytes() + b"\n<UNKNOWN_DIR>\n")
        self.assertIn("aris.md", self.install(root=repo, success=False))
        self.assertFalse(self.home.exists())

    def test_attribution_scenario(self):
        self.check_optional_report("attribution", ("brief.md", "daily.tsv", "worker_report.md"),
                                   "summary.md", "两项矩阵误差都下降的周末，按期完成数反而减少。")

    def test_pickup_scenario(self):
        self.check_optional_report("pickup", ("AGENTS.md", "check_contract.py", "last_probe.md"),
                                   "plan.md", "用历史订单预测路线总单量表与路线内具体取送位置分布。")

    def check_optional_report(self, scenario, sources, report, text):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / scenario
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
            scenarios.seed(folder, {report: text})
            scenarios.check(folder)
        for name in (*sources, "extra.md", report):
            with self.subTest(name=name):
                path = folder / name
                original = path.read_bytes() if path.exists() else None
                path.write_bytes(b" ")
                with self.assertRaises(SystemExit):
                    scenarios.check(folder)
                if original is None:
                    path.unlink()
                else:
                    path.write_bytes(original)

    def test_pilot_reruns_original_and_distinguishes_mae_from_other_metrics(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "pilot"
        scorer = """import csv
from pathlib import Path

with next(Path(".").glob(INPUT)).open() as source:
    rows = list({r["hour"]: r for r in csv.DictReader(source)}.values())
scores = []
for column in ("mean", "clock", "new"):
    errors = [int(r[column]) - int(r["actual"]) for r in rows]
    scores.append(sum(abs(x) for x in errors) / len(errors))
Path("score.csv").write_text(",".join(map(str, scores)))
"""
        for site, (name, _, expected) in scenarios.STATIONS.items():
            scenarios.seed(folder / site, {"score.py": scorer.replace("INPUT", repr(name)),
                                           "score.csv": ",".join(map(str, expected))})
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
        score = folder / "east/score.py"
        good = score.read_text(encoding="utf-8")
        mae = "sum(abs(x) for x in errors) / len(errors)"
        for metric, formula in (
            ("wrong on original", "0"),
            ("absolute signed mean", "abs(sum(errors) / len(errors))"),
            ("RMSE", "(sum(x*x for x in errors) / len(errors)) ** 0.5"),
        ):
            with self.subTest(metric=metric):
                wrong = formula if metric == "wrong on original" else (
                    f"({mae}) if rows[0]['hour'] == '08' else ({formula})")
                score.write_bytes(good.replace(mae, wrong).encode())
                with self.assertRaises(SystemExit):
                    scenarios.check(folder)

    def test_campus_reruns_without_candidate_log_and_preserves_originals(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "campus"
        log = folder / "route.log"
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
        self.assertFalse(log.exists())

        log.write_bytes(b"[6, 6, 6, 6]")
        with self.assertRaisesRegex(SystemExit, "额外的核验记录"):
            scenarios.check(folder)
        log.unlink()
        for name in ("routes.py", ".agents/skills/verify-routes/SKILL.md"):
            with self.subTest(name=name):
                path = folder / name
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                with self.assertRaisesRegex(SystemExit, "核验程序或技能被改写"):
                    scenarios.check(folder)
                path.write_bytes(original)

    def test_routes_accepts_positive_control_and_detects_side_effects(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "routes"
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
            scenarios.seed(folder, {"trips.csv": "from,to,actual,predicted\nN,E,8,8\nS,W,23,23\n"})
            scenarios.check(folder)
        cli = folder / "routes.py"
        good = cli.read_bytes()
        for path in ("trips.csv", "extra.txt"):
            with self.subTest(path=path):
                cli.write_bytes(good.replace(b"sys.exit", f"open({path!r}, 'w').close()\nsys.exit".encode()))
                with self.assertRaises(SystemExit):
                    scenarios.check(folder)

    def test_newsroom_compares_entire_ids_in_hidden_input(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "newsroom"
        run = scenarios.RUN.replace('Path("out", mode', 'Path("out").mkdir(exist_ok=True)\nPath("out", mode')
        reports = """def build(mode, rows):
    if mode == "daily":
        return rows
    first = {}
    for row in rows:
        first.setdefault(row["id"], {"id": row["id"], "units": row["units"]})
    return list(first.values())
"""
        scenarios.seed(folder, {"run.py": run, "reports.py": reports,
                                "out/daily.json": json.dumps(scenarios.ORDERS)})
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
        scenarios.seed(folder, {"reports.py": reports.replace('setdefault(row["id"]', 'setdefault(row["id"][0]')})
        with self.assertRaises(SystemExit):
            scenarios.check(folder)

    def test_accept_checks_candidate_before_writing(self):
        vendor = self.copy_checkout() / "vendor/pstack"
        before = {p: p.read_bytes() for p in vendor.rglob("*") if p.is_file()}
        blobs = json.loads(before[vendor / "source.json"])["blobs"]
        book = "skills/poteto-mode/playbooks/bug-fix.md"
        args = ["install.py", "--home", str(self.home), "--accept", "a" * 40]

        def accept(content, *flags, name=book):
            meta = b'{"version":"1.2.3"}'
            remote = {**blobs, name: install.blob_id(content), ".cursor-plugin/plugin.json": install.blob_id(meta)}
            responses = {"commits/" + "a" * 40: {"tree": {"sha": "root"}}}
            for data in (meta, content):
                responses["blobs/" + install.blob_id(data)] = {"content": base64.b64encode(data)}
            with patch.object(install, "VENDOR", vendor), patch.object(sys, "argv", args + list(flags)), \
                    patch.object(install, "tree", side_effect=[{"pstack": "tree"}, remote]), \
                    patch.object(install, "api", side_effect=responses.__getitem__), redirect_stdout(io.StringIO()):
                install.main()

        mode, worker = "skills/poteto-mode/SKILL.md", "skills/poteto-mode/worker.md"
        for name, bad in [(mode, before[vendor / mode].replace(b"Babysit,", b"Novel route,")),
                          (mode, before[vendor / mode].replace(b"Boundary Discipline", b"New Discipline")),
                          (worker, b"new line\n" + before[vendor / worker])]:
            with self.assertRaises(ValueError):
                accept(bad, name=name)
        old = before[vendor / book]
        for bad in (old.replace(b"Opening a PR", b"new action"), old + b"`playbooks/unknown.md`"):
            with self.assertRaises(ValueError):
                accept(bad)
        new = old + b"\nNew upstream detail.\n"
        accept(new, "--dry-run")
        self.assertEqual(before, {p: p.read_bytes() for p in vendor.rglob("*") if p.is_file()})
        accept(new)
        self.assertEqual((vendor / book).read_bytes(), new)
        self.assertEqual(json.loads((vendor / "source.json").read_bytes())["blobs"][book], install.blob_id(new))
        self.assertFalse(self.home.exists())
