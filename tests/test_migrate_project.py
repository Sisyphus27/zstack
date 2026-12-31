"""Synthetic bindings only. No home directory, live T3 or historical Git checkout."""
import json
import os
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from examples import migrate_project as upgrade
from zstack.project import instructions, read
from zstack.runtime import apply

_RELEASES={"10.3.1":"a96157f", "10.4.0":"68ba7a6", "10.4.1":"1dc416c", "10.5.0":"4fef676",
           "10.6.0":"8f08d18", "10.7.0":"0080c90", "10.8.0":"d04659e", "10.8.1":"eb6c1da",
           "0.10.9":"37b3c3f", "0.10.10":"731ce75", "0.10.11":"1c25c9e", "0.10.12":"0a95f23",
           "0.10.13":"9689ef5", "0.11.0":"1a9cdd3", "0.12.0":"98ed1db", "0.11.1":"d6902fd", "0.11.2":"0f4cdb7",
           "0.11.3":"60c324c8"}
_LEAD_RULES = ("0.11.0", "0.12.0", "0.11.1", "0.11.2", "0.11.3")


def prior_codex(windows, version="0.10.12"):
    """Released Codex paragraphs are matched byte for byte."""
    base = instructions(windows).rstrip("\n")
    if version in _LEAD_RULES:
        return base.removesuffix(upgrade.END) + upgrade._CODEX_0_11_3 + "\n" + upgrade.END
    if version == "0.10.13":
        return base.removesuffix(upgrade.END) + (
            "主控负责研究取舍和最终交付。先定要解决的选择、改判依据和分工。"
            "仅在用户明确授权且仍有效的范围内，把能改变选择的独立子问题交给同机 Codex 原生只读子代理，"
            "让它自选方法，交付有证据的判断或可行方案，说明局限。独立核查交未参与者，不给倾向。"
            "主控并查另一依据，核关键原件后裁决。反例推翻方案而目标未达，主动组织替代并检验分歧。"
            "改题只重查受影响部分。单查、无独立增量、在途或授权不明不派，撤回即停。本条不授权。\n"
        ) + upgrade.END
    return base.removesuffix(upgrade.END) + (
        "每遇研究取舍或依据改变，主控先找能推翻选择的独立检验，列入待办。"
        "若用户已明确授权本范围协作且仍有效，请在定论前派 Codex 原生只读子代理独立核查关键争点，不给倾向。"
        "主控并行核另一依据，核回传原件后裁决。单查、无独立增量、在途或授权不明不派，撤回即停。本条不授权。\n"
    ) + upgrade.END


@lru_cache(maxsize=None)
def _release_files(version):
    """Read one immutable Git snapshot, not a process per source file."""
    repo=Path(__file__).resolve().parents[1]
    data = subprocess.check_output(
        ["git","-C",str(repo),"archive","--format=zip",_RELEASES[version],"zstack","skills/z-mode"],
        stderr=subprocess.PIPE, timeout=10)
    with zipfile.ZipFile(BytesIO(data)) as archive:
        return {n:archive.read(n) for n in archive.namelist() if not n.endswith("/")}


def original_file(test, version, name):
    try:
        return _release_files(version)[name]
    except (FileNotFoundError, subprocess.CalledProcessError):
        test.skipTest(f"{version} release object unavailable")


def original_runtime(test, version):
    return dict({"__main__.py":b"from zstack.project import main\nraise SystemExit(main())\n"},
                **{"zstack/"+name:original_file(test,version,"zstack/"+name) for name in upgrade.RUNTIME_FILES})


class MigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.root = self.folder / "study"
        self.backup = self.folder / "private"
        self.home = self.root / ".zstack"
        self.home.mkdir(parents=True)
        self.archive = self.home / "v10.pyz"
        self.db = self.home / "decision.sqlite"
        self.settings = self.home / "settings.json"
        self.meta = dict(project="study", since="2026-01-01T00:00:00.001Z", base="b" * 16)
        self.settings.write_text(json.dumps(self.meta), encoding="utf-8")
        task = dict(id="sample", kind="probe", title="核对", hypothesis="h", expected="命中",
                    requires=[], workers=["main"], checks={"hit":["eq",True]}, if_held="复核输入",
                    comparison=dict(field="method", candidates=["s"]))
        plan = dict(goal="合成目录", question="能否命中", scope="样例", hypotheses={"h":"命中"},
                    definitions={"s":dict(meaning="样例", source="清单", availability="online")},
                    tasks=[task])
        self.seed = json.dumps(dict(project="study", plan=plan, task="sample", focus="焦点",
                                    evidence={"old": 1}), indent=2, ensure_ascii=False).encode()
        self.actor = dict(project="study", controller="host", epoch=1)
        apply(self.db, "init", dict(self.actor, plan=plan))
        apply(self.db, "focus", dict(self.actor, topic="保留焦点"))
        # Pin a synthetic archive just for these tests. No command may execute it.
        code = {"__main__.py": b'raise AssertionError("ran old package")'}
        pins = patch.dict(upgrade._RELEASES, {upgrade._hash(code): "10.0.0a5"})
        pins.start()
        self.addCleanup(pins.stop)
        with zipfile.ZipFile(self.archive, "x") as z:
            z.writestr("project.json", self.seed)
            for name, data in code.items():
                z.writestr(name, data)
        self.agents = self.root / "AGENTS.md"
        self.gemini = self.root / "GEMINI.md"
        self.agents.write_bytes(self.rules(upgrade._legacy(False)))
        self.gemini.write_bytes((upgrade._legacy(True) + "\n本地规则").encode())

    def rules(self, block):
        return ("\ufeff前文\r\n" + block.replace("\n", "\r\n") + "\r\n后文").encode()

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def migrate(self):
        return upgrade.migrate(self.root, apply=True, backup=self.backup)

    def test_preview_upgrade_and_restore_leave_ledger_and_replay_identity_alone(self):
        before = self.snapshot()
        identity = self.db.stat().st_ino
        cursor = read(self.archive, journal=False)["cursor"]
        preview = upgrade.migrate(self.root)
        self.assertEqual(len(preview["changes"]), 4)
        self.assertFalse(preview["applied"])
        self.assertFalse(preview["evidence_registered"])
        self.assertEqual(before, self.snapshot())
        self.assertFalse(self.backup.exists())
        self.assertTrue(self.migrate()["applied"])
        self.assertEqual(set(p.name for p in self.backup.iterdir()),
                         {"AGENTS.md","GEMINI.md","manifest.json","settings.json","v10.pyz"})
        if os.name != "nt":
            self.assertEqual(self.backup.stat().st_mode & 0o077, 0)
        self.assertEqual(json.loads(self.settings.read_bytes()), dict(self.meta, capture="local-v1"))
        self.assertEqual(self.agents.read_bytes(), self.rules(instructions(False,codex=True).rstrip("\n")))
        self.assertEqual(self.gemini.read_bytes(), (instructions(True) + "本地规则").encode())
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(z.read("project.json"), self.seed)
            self.assertEqual(z.read("zstack/project.py"),
                             (upgrade._SOURCE/"zstack/project.py").read_bytes())
        state = read(self.archive, journal=False)
        self.assertEqual(state["binding"], "local-v1")
        self.assertEqual(state["cursor"], cursor)
        self.assertEqual(state["focus"], "保留焦点")
        self.assertIsNone(state["evidence_version"])
        self.assertEqual(self.db.stat().st_ino, identity)
        self.assertEqual(self.db.read_bytes(), before["decision.sqlite"])
        installed = self.snapshot()
        self.assertFalse(self.migrate()["applied"])
        self.assertFalse(upgrade.migrate(self.root, rollback=self.backup)["applied"])
        self.assertEqual(self.snapshot(), installed)
        self.assertTrue(upgrade.migrate(self.root, apply=True, rollback=self.backup)["applied"])
        self.assertFalse(upgrade.migrate(self.root, apply=True, rollback=self.backup)["applied"])
        self.assertEqual(self.snapshot(), before)

    def test_exact_10_3_1_upgrade_preserves_seed_and_ledger(self):
        self.check_upgrade("10.3.1")

    def test_exact_10_4_0_upgrade_preserves_seed_and_ledger(self):
        self.check_upgrade("10.4.0")

    def test_exact_10_4_1_upgrade_preserves_seed_and_ledger(self):
        self.check_upgrade("10.4.1")

    def test_exact_10_5_0_upgrade_preserves_seed_and_ledger(self):
        self.check_upgrade("10.5.0")

    def test_exact_10_6_0_upgrade_preserves_seed_and_ledger(self):
        self.check_upgrade("10.6.0")

    def test_exact_10_7_0_upgrade_preserves_seed_and_ledger(self):
        self.check_upgrade("10.7.0")

    def test_renumbered_release_round_trips_the_last_installed_project(self):
        self.check_upgrade("10.8.1", rollback=True)

    def test_phase_release_before_unicode_fix(self):
        self.check_upgrade("10.8.0")

    def test_previous_native_workflow_project_upgrade_and_rollback(self):
        self.check_upgrade("0.10.9", rollback=True)

    def test_native_lifecycle_release_upgrade_and_rollback(self):
        self.check_upgrade("0.10.10", rollback=True)

    def test_per_run_observer_release_upgrade_and_rollback(self):
        self.check_upgrade("0.10.11", rollback=True)

    def test_research_lead_upgrade_and_rollback(self):
        self.check_upgrade("0.10.12", rollback=True)

    def test_continuity_upgrade_and_rollback(self):
        self.check_upgrade("0.10.13", rollback=True)

    def test_manual_research_upgrade_and_rollback(self):
        self.check_upgrade("0.11.0", rollback=True)

    def test_0_12_0_upgrade_retry_and_rollback(self):
        self.check_upgrade("0.12.0", rollback=True)

    def test_0_11_1_upgrade_retry_and_rollback(self):
        self.check_upgrade("0.11.1", rollback=True)

    def test_0_11_3_upgrade_retry_and_rollback(self):
        # Digest from the unmodified 0.11.3 Windows installation.
        import hashlib
        raw = (prior_codex(True, "0.11.3") + "\n").encode()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "f1088ff5b84912259c8f12b54085e0b707f64b28d4b57eae559023eea3545eb4")
        self.check_upgrade("0.11.3", rollback=True)

    def test_do_not_restore_removed_codex_policy_on_current_runtime(self):
        self.migrate()
        self.agents.write_bytes(self.rules(instructions(False).rstrip("\n")))
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "customized project rules"):
            upgrade.migrate(self.root)
        self.assertEqual(self.snapshot(), before)

    def check_upgrade(self, version, rollback=False):
        code=original_runtime(self,version)
        self.assertEqual(upgrade._RELEASES.get(upgrade._hash(code)),version)
        with zipfile.ZipFile(self.archive,"w") as z:
            for name,data in dict(code,**{"project.json":self.seed}).items():
                z.writestr(name,data)
        self.settings.write_text(json.dumps(dict(self.meta,capture="local-v1")),encoding="utf-8")
        codex = version in ("0.10.12", "0.10.13", *_LEAD_RULES)
        modern = version == "0.10.11" or codex
        heading="## zstack\n" if modern else "## zstack v10.1\n"
        block = instructions(False).rstrip("\n").replace("## zstack\n", heading)
        if codex:
            for altered in (block, prior_codex(False, version).replace("撤回即停", "撤回不停")):
                self.agents.write_bytes(self.rules(altered))
                snapshot = self.snapshot()
                with self.assertRaisesRegex(ValueError, "customized project rules"):
                    self.migrate()
                self.assertFalse(self.backup.exists())
                self.assertEqual(self.snapshot(), snapshot)
            block = prior_codex(False, version)
        self.agents.write_bytes(self.rules(block))
        self.gemini.write_bytes(instructions(True).replace("## zstack\n",heading).encode())
        original_gemini=self.gemini.read_bytes()
        before=self.db.read_bytes()
        original=self.snapshot()
        result = self.migrate()
        self.assertTrue(result["applied"])
        self.assertEqual((result["previous"], result["target"]), (version, upgrade.__version__))
        if version in _LEAD_RULES:
            self.assertCountEqual(result["changes"], [".zstack/v10.pyz", "AGENTS.md"])
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(z.read("project.json"),self.seed)
        self.assertEqual(read(self.archive,journal=False)["version"],upgrade.__version__)
        self.assertEqual(self.agents.read_bytes(),self.rules(instructions(False,codex=True).rstrip("\n")))
        if modern:
            self.assertEqual(self.gemini.read_bytes(),original_gemini)
        self.assertEqual(self.db.read_bytes(),before)
        if rollback:
            self.assertFalse(upgrade.migrate(self.root)["changes"])
            installed = self.snapshot()
            self.assertFalse(self.migrate()["applied"])
            self.assertEqual(self.snapshot(), installed)
            restored = upgrade.migrate(self.root, apply=True, rollback=self.backup)
            self.assertTrue(restored["applied"])
            self.assertEqual(restored["target"], version)
            self.assertFalse(upgrade.migrate(self.root, apply=True, rollback=self.backup)["applied"])
            self.assertEqual(self.snapshot(), original)
            self.assertEqual(upgrade.migrate(self.root)["previous"], version)

    def test_cli_current_package_preview_does_not_call_t3(self):
        self.migrate()
        result = subprocess.run([sys.executable, "-B", "-m", "examples.migrate_project", str(self.root)],
                                cwd=upgrade._SOURCE, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["changes"], [])

    def test_refuses_custom_rules_and_unrecognized_code_before_backup(self):
        prior = self.agents.read_bytes()
        for changed in [prior.replace(b"v10.pyz", b"custom.pyz"), prior+prior, b"no markers"]:
            self.agents.write_bytes(changed)
            before = self.snapshot()
            with self.assertRaises(ValueError):
                self.migrate()
            self.assertEqual(before, self.snapshot())
        self.agents.write_bytes(prior)
        with zipfile.ZipFile(self.archive, "a") as z:
            z.writestr("custom.py", b"manual change")
        with self.assertRaises(ValueError):
            self.migrate()
        self.assertFalse(self.backup.exists())

    def test_external_backup_and_distinct_files_are_required(self):
        with self.assertRaises(ValueError):
            upgrade.migrate(self.root, apply=True)
        repo = self.folder / "repo"
        (repo / ".git").mkdir(parents=True)
        for target in (self.root / "backup", repo / "backup"):
            with self.assertRaises(ValueError):
                upgrade.migrate(self.root, apply=True, backup=target)
            self.assertFalse(target.exists())
        os.link(self.db, self.folder / "alias.sqlite")
        with self.assertRaises(ValueError):
            self.migrate()
        self.assertFalse(self.backup.exists())

    def test_write_failure_restores_only_the_files_already_replaced(self):
        before = self.snapshot()
        write = upgrade._write

        def fail(path, data):
            if path == self.gemini:
                raise OSError("synthetic failure")
            write(path, data)

        with patch.object(upgrade, "_write", fail), self.assertRaisesRegex(OSError, "synthetic"):
            self.migrate()
        self.assertEqual(before, self.snapshot())

    def test_concurrent_changes_survive_automatic_rollback(self):
        before = self.snapshot()
        write = upgrade._write

        def concurrent(path, data):
            write(path, data)
            if path == self.archive:
                self.gemini.write_bytes(b"new local edit")

        with patch.object(upgrade, "_write", concurrent), self.assertRaisesRegex(ValueError, "concurrent"):
            self.migrate()
        self.assertEqual(self.snapshot(), {**before, "GEMINI.md": b"new local edit"})

    def test_concurrent_decision_prevents_switch_and_is_never_reverted(self):
        before = self.snapshot()
        backup = upgrade._backup

        def concurrent(*args):
            backup(*args)
            apply(self.db, "focus", dict(self.actor, topic="新版焦点"))

        with patch.object(upgrade, "_backup", concurrent), self.assertRaisesRegex(ValueError, "concurrent"):
            self.migrate()
        self.assertEqual(read(self.archive, journal=False)["focus"], "新版焦点")
        self.assertEqual(self.snapshot(), {**before, "decision.sqlite": self.db.read_bytes()})

    def test_rollback_rejects_stale_or_changed_backup(self):
        self.migrate()
        self.gemini.write_bytes(self.gemini.read_bytes()+b"manual")
        before = self.snapshot()
        with self.assertRaises(ValueError):
            upgrade.migrate(self.root, rollback=self.backup, apply=True)
        self.assertEqual(self.snapshot(), before)
