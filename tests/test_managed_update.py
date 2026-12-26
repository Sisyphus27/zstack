"""Offline checks on a disposable profile and synthetic, dynamically pinned release."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import install
from examples import managed_update, migrate_project
from examples.bundle import bundle
from examples.rehearse import PLAN
from examples.switch import V10_1A6
from test_migrate_project import original_file, original_runtime
from zstack.project import activate


class ManagedUpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="PRIVATE update ")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "home"
        self.root = self.base / "study"
        self.root.mkdir()
        self.backup = self.base / "backup"
        with redirect_stdout(StringIO()):
            _, originals = install.local_files()
            sources = {n: (install.SKILL / n).read_bytes() for n in install.SKILL_FILES}
            install.install(self.home, originals, sources, False, provider_repair=False)
            install.sync(self.home, False)
        seed = self.base / "seed.zip"
        bundle(dict(project="study", task="baseline", plan=PLAN, focus="sample", evidence={}), seed)
        activate(seed, self.root)
        self.archive = self.root / ".zstack/v10.pyz"
        self.db = self.root / ".zstack/decision.sqlite"
        self.module = self.home / ".zstack/runtime/zstack/__init__.py"
        with zipfile.ZipFile(self.archive) as z:
            code = {n: z.read(n) for n in z.namelist() if n != "project.json"}
            self.seed = z.read("project.json")
        code["zstack/__init__.py"] += b"\n# Synthetic predecessor\n"
        self.replace_module(code["zstack/__init__.py"])
        with zipfile.ZipFile(self.archive, "w") as z:
            for name, data in code.items():
                z.writestr(name, data)
            z.writestr("project.json", self.seed)
        pins = patch.dict(migrate_project._RELEASES, {migrate_project._hash(code): "prior"})
        pins.start()
        self.addCleanup(pins.stop)

    def replace_module(self, data):
        self.module.write_bytes(data)
        manifest = self.module.parents[1] / ".zstack-runtime.json"
        meta = json.loads(manifest.read_bytes())
        meta["files"][self.module.name] = install.blob_id(data)
        manifest.write_bytes((json.dumps(meta, sort_keys=True, indent=2) + "\n").encode())

    def snapshot(self):
        return {p: p.read_bytes() for base in (self.home, self.root)
                for p in base.rglob("*") if p.is_file()}

    def update(self, action="apply"):
        with redirect_stdout(StringIO()):
            return managed_update.update(action, self.root, self.home, self.backup)

    def test_preview_apply_and_idempotent_cli(self):
        before = self.snapshot()
        preview = self.update("check")
        self.assertEqual((preview["host_pending"], preview["pending"]), (2, 3))
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.snapshot(), before)
        result = self.update()
        self.assertEqual(result, dict(preview, applied=True, pending=0, host_pending=0))
        self.assertEqual((self.backup/"project/v10.pyz").read_bytes(), before[self.archive])
        self.assertEqual((self.backup/"host"/self.module.relative_to(self.home)).read_bytes(),
                         before[self.module])
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(z.read("project.json"), self.seed)
            self.assertEqual(z.read("zstack/__init__.py"), self.module.read_bytes())
        self.assertEqual(self.db.read_bytes(), before[self.db])
        installed = self.snapshot()
        command = [sys.executable, "-I", "-S", "-B", managed_update.__file__, "apply",
                   "--home", str(self.home), "--directory", str(self.root)]
        run = subprocess.run(command, cwd=self.base, capture_output=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn(b"PRIVATE", run.stdout + run.stderr)
        self.assertEqual(json.loads(run.stdout), dict(result, applied=False))
        self.assertEqual(self.snapshot(), installed)

    def test_custom_mapping_and_unrecognized_runtime_are_preserved(self):
        mapping = self.home / ".codex/skills/z-mode/overlay.md"
        old = mapping.read_bytes()
        mapping.write_bytes(old + b"local")
        before = self.snapshot()
        with self.assertRaises(managed_update.ManualReview):
            self.update()
        self.assertEqual(self.snapshot(), before)
        mapping.write_bytes(old)
        # A matching local manifest cannot authorize an unpinned build.
        self.replace_module(self.module.read_bytes() + b"# local\n")
        before = self.snapshot()
        with self.assertRaises(managed_update.ManualReview):
            self.update()
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.snapshot(), before)

    def prior_rules(self):
        # Synthetic pin, independent of git history and of the installed home.
        template = b"prior <PSTACK_DIR>/one <PSTACK_DIR>/two\n"
        pin = patch.object(managed_update, "_A6_MAPPING", sha256(template).hexdigest())
        pin.start()
        self.addCleanup(pin.stop)
        prefix = (self.home / ".pstack").as_posix()
        desired = {}
        for client in (".codex/skills", ".gemini/config/skills"):
            directory = self.home / client / "z-mode"
            for name, content in (("SKILL.md", V10_1A6.encode()), ("harness-t3.md", template)):
                path = directory / name
                desired[path] = path.read_bytes()
                path.write_bytes(content.replace(b"<PSTACK_DIR>", prefix.encode()))
        return desired

    def test_prior_rules_migrate_together_and_reject_unknown_changes(self):
        desired = self.prior_rules()
        before = self.snapshot()
        prefix = (self.home / ".pstack").as_posix().encode()
        for path in desired:
            for custom in (before[path] + b"local", before[path].replace(prefix, b"<PSTACK_DIR>")):
                path.write_bytes(custom)
                edited = self.snapshot()
                with self.assertRaises(ValueError):
                    self.update()
                self.assertFalse(self.backup.exists())
                self.assertEqual(self.snapshot(), edited)
            path.write_bytes(before[path])
        self.assertEqual(self.update("check")["host_pending"],
                         2 + sum(before[p] != target for p, target in desired.items()))
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(self.update()["applied"])
        for path, target in desired.items():
            self.assertEqual(path.read_bytes(), target)
            if before[path] != target:
                backup = self.backup / "host" / path.relative_to(self.home)
                self.assertEqual(backup.read_bytes(), before[path])
        self.assertEqual(self.update("check")["pending"], 0)

    def test_10_3_1_managed_upgrade_accepts_only_exact_predecessor(self):
        self.check_managed_upgrade("10.3.1")

    def test_10_4_0_managed_upgrade_accepts_only_exact_predecessor(self):
        self.check_managed_upgrade("10.4.0")

    def test_10_4_1_managed_upgrade_accepts_only_exact_predecessor(self):
        self.check_managed_upgrade("10.4.1")

    def test_10_5_0_managed_upgrade_preserves_local_policy_and_checks_guide(self):
        self.check_managed_upgrade("10.5.0")

    def test_10_6_0_managed_upgrade_preserves_local_policy_and_checks_guide(self):
        self.check_managed_upgrade("10.6.0")

    def test_10_7_0_managed_upgrade_preserves_local_policy_and_checks_guide(self):
        self.check_managed_upgrade("10.7.0")

    def check_managed_upgrade(self, version):
        code=original_runtime(self,version)
        mapping=original_file(self,version,"skills/z-mode/harness-t3.md")
        launcher=original_file(self,version,"skills/z-mode/SKILL.md")
        prefix=(self.home/".pstack").as_posix().encode()
        for client in (".codex/skills",".gemini/config/skills"):
            path=self.home/client/"z-mode"
            if version in ("10.5.0","10.6.0","10.7.0"):
                guide=original_file(self,version,"skills/z-mode/references/research.md")
                (path/"references/research.md").write_bytes(guide.replace(b"<PSTACK_DIR>",prefix))
            else:
                (path/"references/research.md").unlink()
                (path/"references").rmdir()
            (path/"harness-t3.md").write_bytes(mapping.replace(b"<PSTACK_DIR>",prefix))
            (path/"SKILL.md").write_bytes(launcher.replace(b"<PSTACK_DIR>",prefix))
        runtime=self.module.parent
        manifest=runtime.parent/".zstack-runtime.json"
        meta=json.loads(manifest.read_bytes())
        for member,data in code.items():
            if member.startswith("zstack/"):
                name=Path(member).name
                (runtime/name).write_bytes(data)
                meta["files"][name]=install.blob_id(data)
        manifest.write_bytes((json.dumps(meta,sort_keys=True,indent=2)+"\n").encode())
        with zipfile.ZipFile(self.archive,"w") as z:
            for name,data in dict(code,**{"project.json":self.seed}).items():
                z.writestr(name,data)
        ledger=self.db.read_bytes()
        installed=self.home/".codex/skills/z-mode/harness-t3.md"
        installed.write_bytes(installed.read_bytes()+b"local edit")
        with self.assertRaises(ValueError):
            self.update()
        installed.write_bytes(mapping.replace(b"<PSTACK_DIR>",prefix))
        result=self.update()
        self.assertEqual((result["version"],result["pending"]),(managed_update.__version__,0))
        self.assertIn(b"principle-model-the-domain", (installed.parent/"references/research.md").read_bytes())
        self.assertIn(b"agent-transcripts/",installed.read_bytes())
        self.assertEqual(self.db.read_bytes(),ledger)

    def test_postflight_failure_rolls_back_both_layers(self):
        self.prior_rules()
        before = self.snapshot()
        preflight = managed_update._preflight

        def fail_after_project(home, root):
            if self.archive.read_bytes() != before[self.archive]:
                self.assertNotEqual(self.module.read_bytes(), before[self.module])
                raise ValueError("synthetic postflight failure")
            return preflight(home, root)

        with patch.object(managed_update, "_preflight", fail_after_project):
            with self.assertRaisesRegex(ValueError, "synthetic postflight"):
                self.update()
        self.assertEqual(self.snapshot(), before)
