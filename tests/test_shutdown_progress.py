"""Shutdown observer tests use fake resources and never stop a running team."""

import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from backend.shutdown_progress import ShutdownProgress, TeamInfo


class ShutdownTests(TestCase):
    def setUp(self):
        self.progress = ShutdownProgress()
        self.progress.metadata = TeamInfo("X-Men", "Danger Room", 123, True, "team.lock", "profile.lock")
        config = SimpleNamespace(workspaces=[{"name": "Leaders", "layout": {"a": {}}}])
        pane = SimpleNamespace(process=SimpleNamespace(pid=456), definition={"title": "Alpha"})
        self.state = SimpleNamespace(layout=SimpleNamespace(config=config), panes={"a": pane})

    def events(self, child):
        return [json.loads(call.args[0]) for call in child.stdin.write.call_args_list]

    @patch("backend.shutdown_progress.subprocess.Popen")
    def test_owned_chat_and_details(self, spawn):
        self.progress.start(self.state)
        self.progress.start(self.state)
        spawn.assert_called_once()
        team, steps, lines = self.events(spawn.return_value)[0]
        self.assertEqual(team, "X-Men")
        self.assertEqual(steps["chat"], "Stop Danger Room")
        details = " ".join(lines)
        for text in ("Danger Room", "123", "Leaders", "Alpha", "456", "team.lock", "profile.lock"):
            self.assertIn(text, details)

    @patch("backend.shutdown_progress.subprocess.Popen")
    def test_shared_chat_omitted(self, spawn):
        self.progress.metadata = self.progress.metadata._replace(owned=False)
        self.progress.start(self.state)
        _, steps, lines = self.events(spawn.return_value)[0]
        self.assertNotIn("chat", steps)
        self.assertIn("left running", " ".join(lines))

    @patch("backend.shutdown_progress.subprocess.Popen")
    def test_failure_preserved_through_unlock(self, spawn):
        self.progress.start(self.state)
        with self.assertRaises(TimeoutError):
            self.progress.run("connections", Mock(side_effect=TimeoutError()))
        self.progress.run("profile", Mock())
        self.progress.close()
        self.assertEqual(self.events(spawn.return_value)[1:], [["connections", "TimeoutError"], ["profile", None]])
        spawn.return_value.stdin.close.assert_called_once()

    @patch("backend.shutdown_progress.subprocess.Popen", side_effect=OSError)
    def test_window_failure_never_blocks_cleanup(self, spawn):
        self.progress.start(self.state)
        release = Mock()
        self.progress.run("team", release)
        release.assert_called_once()
