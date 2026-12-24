"""Blind marker delivery at the native hook boundary, without a model or user data."""
import unittest

import test_daily as fixture
from examples.trial_feedback import LABEL, trial


class BlindFeedbackTests(unittest.TestCase):
    def sample(self, provider, rotate):
        host = fixture.DailyTests()
        self.addCleanup(host.doCleanups)
        host.setUp()
        host.root = host.base/"blind"
        host.root.mkdir()
        with host.conn as db:
            db.execute("UPDATE projection_projects SET workspace_root=? WHERE project_id='p'",
                       (str(host.root),))
        marker = trial(host.root, rotate)
        host.thread(provider=provider)
        prompt = f"只返回当前「{LABEL}」，未见则答 NONE，禁用工具和技能。"
        for rule in ("AGENTS.md", "GEMINI.md"):
            self.assertNotIn(marker,(host.root/rule).read_text(encoding="utf-8"))
        self.assertNotIn(marker,prompt)
        fields = dict(prompt=prompt) if provider=="codex" else dict(lastUserInput=prompt)
        self.assertEqual(host.hook(provider,session="other",**fields),{})
        reply = host.hook(provider,**fields)
        text = (reply["hookSpecificOutput"]["additionalContext"] if provider=="codex"
                else reply["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertIn(LABEL+" "+marker,text)
        self.assertEqual(host.hook(provider,**fields),{})
        with self.assertRaisesRegex(ValueError,"empty"):
            trial(host.root,rotate=True)
        return marker,text

    def test_independent_markers_in_both_real_callback_commands(self):
        for provider in ("codex","antigravity"):
            with self.subTest(provider=provider):
                first,_ = self.sample(provider,False)
                second,text = self.sample(provider,True)
                self.assertNotEqual(first,second)
                self.assertNotIn(first,text)
