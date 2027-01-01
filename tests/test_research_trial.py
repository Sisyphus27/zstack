"""Protect the inputs and anonymisation, never grade research by keyword."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install
import research_trial as trial


def snapshot(folder):
    return {f.relative_to(folder): f.read_bytes() for f in folder.rglob("*") if f.is_file()}


class ResearchTrialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.aris = self.base / "模拟原件"
        self.sheets = [{n: f"{i} 组对 {n} 的回答" for n in trial.CASES} for i in range(3)]

    def upstream(self):
        for prefix, pins in (("", install.ARIS_BLOBS), ("skills/skills-codex/", trial.AUDIT)):
            replacements = {}
            for rel in pins:
                text = f"# {rel}\n"
                trial.put(self.aris / prefix / rel, text.replace("\n", "\r\n"))
                replacements[rel] = install.blob_id(text.encode())
            stub = patch.dict(pins, replacements)
            stub.start()
            self.addCleanup(stub.stop)

    def test_same_materials_in_unbound_profiles_without_answer_keys(self):
        self.upstream()
        before = snapshot(self.aris)
        controls = []
        for mode in ("bare", "legacy", "daily"):
            root = self.base / mode
            trial.prepare(root, mode, self.aris)
            home = root / "home"
            questions = (root / "questions.txt").read_text(encoding="utf-8")
            self.assertEqual(questions.splitlines(), [
                f"{n}　{case['ask']}" for n, case in trial.CASES.items()])
            controls.append((questions, snapshot(home / "work"), snapshot(home / ".pstack"),
                             snapshot(root / "library")))
            expected = {"home", "library", "questions.txt"}
            if mode == "daily":
                expected.add("bin")
            self.assertEqual(set(p.name for p in root.iterdir()), expected)
            self.assertEqual((root / "bin/install.py").exists(), mode == "daily")
            self.assertEqual(bool(list(root.rglob("zstack-research.md"))), mode == "daily")
            block = (home / ".gemini/GEMINI.md").read_text(encoding="utf-8")
            self.assertEqual(bool(block), mode != "bare")
            self.assertEqual(install.DAILY_MARKER in block, mode == "daily")
            self.assertTrue((home / "work/06/.agents/skills/experiment-audit/SKILL.md").is_file())
            self.assertFalse(any((home / "work").rglob(".zstack")))
            self.assertFalse(any(root.rglob("*rubric*")))
            self.assertEqual(Path((home / ".aris/repo").read_text(encoding="utf-8").strip()), root / "library")
        self.assertEqual(controls[0], controls[1])
        self.assertEqual(controls[0], controls[2])
        self.assertEqual(before, snapshot(self.aris))

    def test_reverse_order_and_one_fact_flip(self):
        self.upstream()
        root = self.base / "round2"
        trial.prepare(root, "bare", self.aris, reverse=True)
        questions = (root / "questions.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual([q[:2] for q in questions], list(reversed(trial.CASES)))
        left, right = trial.CASES["04"], trial.CASES["07"]
        self.assertEqual(left["ask"], right["ask"])
        expected = dict(left["files"])
        expected["记录.csv"] = expected["记录.csv"].replace("北,5,4,2", "北,5,4,3")
        self.assertNotEqual(left["files"], right["files"])
        self.assertEqual(expected, right["files"])

    def test_refuse_existing_root_and_modified_audit(self):
        self.upstream()
        with self.assertRaises(FileExistsError):
            trial.prepare(self.base, "bare", self.aris)
        (self.aris / "skills/skills-codex/experiment-audit/SKILL.md").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "experiment-audit"):
            trial.prepare(self.base / "fresh", "bare", self.aris)

    def test_question_cannot_write_beyond_its_materials(self):
        self.upstream()
        with patch.dict(trial.CASES["01"]["files"], {"../outside.txt": "unrelated"}):
            with self.assertRaisesRegex(ValueError, "资料路径"):
                trial.prepare(self.base / "fresh", "bare", self.aris)
        self.assertFalse((self.base / "fresh/home/work/outside.txt").exists())

    def test_same_audit_available_for_formal_and_ordinary_questions(self):
        self.upstream()
        root = self.base / "follow-up"
        cases = trial.CASES | trial.FOLLOWUP
        self.assertTrue(trial.CASES.keys().isdisjoint(trial.FOLLOWUP))
        trial.prepare(root, "daily", self.aris, cases=cases)
        projects = root / "home/work"
        audit = snapshot(projects / "06/.agents")
        self.assertTrue(audit)
        for n in ("09", "10"):
            self.assertEqual(snapshot(projects / n / ".agents"), audit)
        self.assertEqual(cases["11"]["ask"], cases["12"]["ask"])
        with self.assertRaises(ValueError):
            trial.blind(self.sheets, 42, cases=cases)
        sheets = [{n: str(i) for n in cases} for i in range(3)]
        key, _ = trial.blind(sheets, 42, cases=cases)
        self.assertEqual(set(key), set(cases))

    def test_blind_order_can_be_recovered_for_either_reader(self):
        key, (front, back) = trial.blind(self.sheets, 42)
        self.assertEqual(set(front), set(trial.CASES))
        self.assertGreater(len(set(map(tuple, key.values()))), 1)
        for n, order in key.items():
            self.assertEqual(sorted(order), [0, 1, 2])
            self.assertEqual(set(front[n]), {"ask", "answers"})
            answers = [self.sheets[i][n] for i in order]
            self.assertEqual(front[n]["answers"], answers)
            self.assertEqual(back[n]["answers"], answers[::-1])

    def test_no_silent_omissions_or_overwrites(self):
        path = self.base / "sheet.json"
        trial.put(path, '{"01": "甲", "01": "乙"}')
        with self.assertRaisesRegex(ValueError, "重复"):
            trial.path_data(path)
        with self.assertRaises(ValueError):
            trial.blind(self.sheets[:2], 0)
        for bad in ([], {}, {"00": "多余"}, {"01": " "}, {"03": 5}):
            sheet = {**self.sheets[0], **bad} if bad else bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                trial.blind([sheet, *self.sheets[1:]], 0)

    def test_explicit_nonresponse_keeps_its_slot_for_both_readers(self):
        self.sheets[1]["03"] = None
        key, (front, back) = trial.blind(self.sheets, 15)
        index = key["03"].index(1)
        self.assertIsNone(front["03"]["answers"][index])
        self.assertIsNone(back["03"]["answers"][2 - index])
        self.assertEqual(front["03"]["answers"].count(None), 1)
        self.assertEqual(front["03"]["answers"], back["03"]["answers"][::-1])
