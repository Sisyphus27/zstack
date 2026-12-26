"""Temporary project configurations and local Git fixtures only."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples import local_hooks


class HookTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        self.home = folder / "fake-home"
        self.home.mkdir()
        fake = patch.object(Path, "home", return_value=self.home)
        fake.start()
        self.addCleanup(fake.stop)
        self.root = folder / "test study"
        self.root.mkdir()
        self.codex = self.root / ".codex/hooks.json"
        self.anti = self.root / ".agents/hooks.json"
        self.commands = {k: f'"{sys.executable}" -I -B "{folder / "zstack/context.py"}" context --provider {k}'
                         for k in ("codex", "antigravity")}

    def configure(self, **args):
        return local_hooks.configure(self.root, self.commands, **args)

    def git(self, *args):
        env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", HOME=str(self.home))
        subprocess.run(["git", *args], cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, check=True, timeout=10)

    def test_preview_exact_settings_idempotence_and_removal(self):
        preview = self.configure()
        self.assertEqual(preview, dict(action="install", applied=False,
                                       changed=[".codex/hooks.json", ".agents/hooks.json"]))
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertTrue(self.configure(apply=True)["applied"])
        for provider, path in (("codex",self.codex), ("antigravity",self.anti)):
            handler = dict(type="command", command=self.commands[provider], timeout=3)
            if provider == "codex":
                expected = {"hooks":{k:[{"hooks":[handler]}] for k in ("PostToolUse","UserPromptSubmit")}}
            else:
                expected = {"zstack-feedback":{"PreInvocation":[handler]}}
            self.assertEqual(json.loads(path.read_bytes()), expected)
        self.assertFalse(self.configure(apply=True)["applied"])
        self.assertEqual(len(self.configure(remove=True)["changed"]), 2)
        self.assertTrue(self.configure(remove=True, apply=True)["applied"])
        self.assertFalse(self.codex.exists() or self.anti.exists())
        self.assertFalse(self.configure(remove=True, apply=True)["applied"])
        self.assertEqual(list(self.home.iterdir()), [])

    def test_stop_is_separate_opt_in_preserved_on_rebind_and_removed_by_exact_match(self):
        self.codex.parent.mkdir()
        original = {"hooks":{"Stop":[{"hooks":[{"type":"command","command":"echo unrelated"}]}]}}
        self.codex.write_text(json.dumps(original),encoding="utf-8")
        self.configure(apply=True)
        before = self.codex.read_bytes()
        self.assertEqual(json.loads(before)["hooks"]["Stop"], original["hooks"]["Stop"])
        self.assertFalse(self.configure(stop=True)["applied"])
        self.assertEqual(self.codex.read_bytes(),before)
        self.assertTrue(self.configure(stop=True,apply=True)["applied"])
        groups = json.loads(self.codex.read_bytes())["hooks"]
        self.assertEqual(groups["Stop"][0],original["hooks"]["Stop"][0])
        self.assertEqual(groups["Stop"][1]["hooks"][0]["command"],self.commands["codex"]+" --stop")
        self.assertFalse(self.configure(apply=True)["applied"])
        self.assertFalse(self.configure(stop=True,apply=True)["applied"])
        new = self.commands["codex"]+" --new"
        with local_hooks.stage(self.root,{"codex":new},apply=True,
                               previous=lambda p: (self.commands[p],)) as result:
            self.assertTrue(result["applied"])
        after=json.loads(self.codex.read_bytes())["hooks"]
        self.assertEqual(after["Stop"][1]["hooks"][0]["command"],new+" --stop")
        local_hooks.configure(self.root,{"codex":new},apply=True,stop=False)
        self.assertEqual(json.loads(self.codex.read_bytes())["hooks"]["Stop"],original["hooks"]["Stop"])
        local_hooks.configure(self.root,{"codex":new},apply=True,stop=True)
        local_hooks.configure(self.root,{"codex":new},apply=True,remove=True)
        self.assertEqual(json.loads(self.codex.read_bytes()),original)

    def test_removing_stop_never_installs_or_rewrites_other_events(self):
        self.assertEqual(self.configure(stop=False,apply=True),
                         dict(action="remove-stop",applied=False,changed=[]))
        self.assertFalse(self.codex.exists() or self.anti.exists())
        local_hooks.configure(self.root,{"codex":self.commands["codex"]},stop=True,apply=True)
        partial=json.loads(self.codex.read_bytes())
        del partial["hooks"]["PostToolUse"]
        self.codex.write_text(json.dumps(partial),encoding="utf-8")
        self.assertTrue(self.configure(stop=False,apply=True)["applied"])
        self.assertEqual(list(json.loads(self.codex.read_bytes())["hooks"]),["UserPromptSubmit"])
        self.assertFalse(self.anti.exists())

    def test_unrelated_keys_handlers_and_newlines_survive(self):
        old = {"hooks":{"PostToolUse":[{"matcher":"test", "hooks":[{"type":"command","command":"local"}]}],
                        "Stop":[]}, "other":"原有配置"}
        custom = {"mine":{"PreInvocation":[{"type":"command", "command":"old"}]}}
        self.codex.parent.mkdir()
        self.anti.parent.mkdir()
        self.codex.write_bytes((json.dumps(old)+"\r\n").encode("utf-8-sig"))
        self.anti.write_text(json.dumps(custom), encoding="utf-8")
        self.configure(apply=True)
        self.assertTrue(self.codex.read_bytes().startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", self.codex.read_bytes())
        self.assertEqual(json.loads(self.codex.read_bytes())["hooks"]["PostToolUse"][0],
                         old["hooks"]["PostToolUse"][0])
        self.configure(apply=True, remove=True)
        self.assertEqual(json.loads(self.codex.read_bytes()), old)
        self.assertEqual(json.loads(self.anti.read_bytes()), custom)
        self.codex.write_bytes(b'{"hooks": {}}')
        self.assertFalse(self.configure(apply=True, remove=True)["applied"])
        self.assertEqual(self.codex.read_bytes(), b'{"hooks": {}}')

    def test_conflict_preflight_prevents_both_writes(self):
        self.anti.parent.mkdir()
        for content in (b'{"zstack-feedback": {}}', b'{"a":0,"a":1}', b'[]', b'broken'):
            self.anti.write_bytes(content)
            with self.assertRaises(ValueError):
                self.configure(apply=True)
            self.assertFalse(self.codex.parent.exists())
            self.assertEqual(self.anti.read_bytes(), content)
        self.anti.unlink()
        self.configure(apply=True)
        data = json.loads(self.codex.read_bytes())
        data["hooks"]["PostToolUse"][0]["hooks"][0]["timeout"] = 5
        self.codex.write_bytes(json.dumps(data).encode())
        for remove in (False, True):
            with self.assertRaises(ValueError):
                self.configure(apply=True, remove=remove)
            self.assertEqual(json.loads(self.codex.read_bytes()), data)
            self.assertTrue(self.anti.exists())

    def test_global_linked_or_non_absolute_targets_are_never_changed(self):
        with self.assertRaises(ValueError):
            local_hooks.configure(self.home, self.commands, apply=True)
        for commands in ({}, {"unknown":"/tmp/never"}, {"codex":"python3 context"},
                         {"codex":self.commands["codex"]+"; other"}, {"codex":"/tmp/a\nb"}):
            with self.assertRaises(ValueError):
                local_hooks.configure(self.root, commands, apply=True)
        self.anti.parent.mkdir()
        private = self.home / "unrelated"
        private.write_bytes(b"{}")
        os.link(private, self.anti)
        with self.assertRaises(ValueError):
            self.configure(apply=True)
        self.assertFalse(self.codex.exists())
        self.assertEqual(private.read_bytes(), b"{}")

    @unittest.skipUnless(shutil.which("git"), "requires local Git")
    def test_git_requires_local_ignore_and_rejects_tracked_files(self):
        self.git("init", "--quiet")
        with self.assertRaisesRegex(ValueError, "info/exclude"):
            self.configure(apply=True)
        self.assertFalse(self.codex.parent.exists())
        exclude = self.root / ".git/info/exclude"
        exclude.write_bytes(b"/.codex/hooks.json\n/.agents/hooks.json\n")
        self.assertTrue(self.configure(apply=True)["applied"])
        self.git("add", "-f", "--", ".agents/hooks.json")
        with self.assertRaisesRegex(ValueError, "tracked"):
            self.configure(apply=True, remove=True)
        self.assertTrue(self.codex.exists() and self.anti.exists())
        self.assertEqual(exclude.read_bytes(), b"/.codex/hooks.json\n/.agents/hooks.json\n")
        self.assertFalse((self.root / ".gitignore").exists())

    def test_failure_rolls_back_first_file_and_leaves_newer_edits_intact(self):
        write = local_hooks._write

        def fail(path, data):
            if path == self.anti:
                raise OSError("synthetic failure")
            write(path, data)

        with patch.object(local_hooks, "_write", fail), self.assertRaises(OSError):
            self.configure(apply=True)
        self.assertEqual(list(self.root.iterdir()), [])

        def concurrent(path, data):
            write(path, data)
            if path == self.codex and data is not None:
                self.anti.parent.mkdir()
                self.anti.write_bytes(b'{"other":true}')

        with patch.object(local_hooks, "_write", concurrent), self.assertRaisesRegex(ValueError, "changed"):
            self.configure(apply=True)
        self.assertFalse(self.codex.exists())
        self.assertEqual(self.anti.read_bytes(), b'{"other":true}')

    def test_conflicting_old_daily_hook_with_quoted_path_on_either_platform(self):
        self.codex.parent.mkdir()
        for command in [
                "'/path with spaces/python3' -I -S -B '/trusted copy/examples/daily.py' hook --epoch 2",
                r'"C:\Program Files\python.exe" -I -S -B "D:\trusted copy\examples\daily.py" hook --epoch 2']:
            old = dict(type="command", command=command, timeout=3)
            raw = json.dumps({"hooks":{"UserPromptSubmit":[{"hooks":[old]}]}}).encode()
            self.codex.write_bytes(raw)
            with self.assertRaisesRegex(ValueError, "conflicting"):
                self.configure(apply=True)
            self.assertEqual(self.codex.read_bytes(), raw)
            self.assertFalse(self.anti.exists())

    def test_fixed_absolute_command_with_spaces_and_single_provider(self):
        executable = self.home / "Application Files" / "python"
        script = self.home / "trusted copy/examples/daily.py"
        cmd = f'"{executable}" -I -S -B "{script}" hook --directory "{self.root}" --provider codex'
        result = local_hooks.configure(self.root, {"codex":cmd}, apply=True)
        self.assertEqual(result["changed"], [".codex/hooks.json"])
        self.assertNotIn(str(self.root), str(result))
        self.assertFalse(self.anti.exists())
        hooks = json.loads(self.codex.read_bytes())["hooks"]
        self.assertEqual(hooks["UserPromptSubmit"][0]["hooks"][0]["command"], cmd)
