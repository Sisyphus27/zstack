"""Offline contract and decision paths for the opt-in T3 adapter."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from examples import t3_research


class ResearchFlowTests(unittest.TestCase):
    def test_registration_is_explicit_and_staging_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "research.ts"
            args = [sys.executable, "-B", t3_research.__file__, "--project", "room", "--desk", "intake",
                    "--model", "local-model", "--effort", "high", "--out", dest]
            subprocess.run(args, capture_output=True, check=True)
            self.assertEqual(dest.read_text("utf8"),
                             t3_research.render(["room"], "local-model", "high", desk="intake"))
            dest.write_bytes(b"previous definition")
            self.assertNotEqual(subprocess.run(args, capture_output=True).returncode, 0)
            self.assertEqual(dest.read_bytes(), b"previous definition")

    def test_reject_unscoped_projects_and_permission_changes(self):
        for projects in ([], ["."], ["../room"], ["C:\\room"], ["x\n"], ["intake"]):
            with self.subTest(projects=projects), self.assertRaises(ValueError):
                t3_research.render(projects, "local-model", "high", desk="intake")
        with self.assertRaises(ValueError):
            t3_research.render(["room"], "local-model", "high", desk="intake", runtime_mode="full-access")

    @unittest.skipUnless(shutil.which("node"), "T3 workflow behavior requires Node with TS support")
    def test_host_receipts_corrections_and_independence(self):
        supported = subprocess.run(["node", "-e",
            "process.exit(typeof require('node:module').stripTypeScriptTypes === 'function' ? 0 : 1)"])
        if supported.returncode:
            self.skipTest("Node lacks TypeScript support")
        body = t3_research.render(["room"], "local-model", "high", desk="intake")
        result = subprocess.run(["node", Path(__file__).with_name("t3_research.mjs")],
                                input=body.encode(), capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf8", "replace"))
