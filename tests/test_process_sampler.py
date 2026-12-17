import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests._test_paths import TEMP
from tooling.process_sampler import Process, Recording, activity, bootstrap_roots, chrome_roots, qualification, scope


def process(pid, parent, name, *args, started=None, cpu=1):
    return Process(pid, parent, started if started is not None else pid, name, args, cpu, 1024, 4096)


class ProcessSamplerTest(unittest.TestCase):
    def test_classifies_only_the_target_tree_and_profile(self):
        profile = Path("browser-profile").resolve()
        processes = {
            item.pid: item for item in (
                process(1, 0, "pythonw.exe"),
                process(2, 1, "openconsole.exe"),
                process(3, 1, "python.exe", "pane_bootstrap.py", "wrapper.py"),
                process(4, 3, "python.exe", "pane_bootstrap.py", "wrapper.py"),
                process(5, 4, "python.exe", "wrapper.py", "--name", "C5"),
                process(6, 5, "codex.exe"),
                process(7, 6, "conhost.exe"),
                process(8, 0, "chrome.exe", f"--user-data-dir={profile}"),
                process(9, 8, "chrome.exe", "--type=renderer"),
                process(10, 0, "chrome.exe", f"--user-data-dir={profile}-other"),
                process(11, 8, "chrome.exe", "--type=renderer", started=7),
                process(12, 6, "python.exe", "tooling.process_sampler"),
                process(13, 12, "python.exe"),
            )
        }
        roots = chrome_roots(processes, profile)
        selected, names = scope(processes, [(processes[1], "server"), (roots[0], "chrome")], exclude={12})
        self.assertEqual([p.pid for p in roots], [8])
        self.assertEqual({pid: group for pid, (_, group) in selected.items()},
                         {1: "server", 2: "console", 3: "bootstrap", 4: "bootstrap", 5: "wrapper",
                          6: "agent", 7: "console", 8: "chrome", 9: "chrome"})
        self.assertEqual(bootstrap_roots(selected), 1)
        self.assertEqual(names, {"c5"})

    def test_activity_counts_only_fresh_scoped_agents(self):
        token = "a" * 64
        status = {
            "c1": {"available": True, "activity_known": True, "needs_input": False, "busy": True},
            "c2": {"available": True, "activity_known": True, "needs_input": True, "busy": True},
            "elsewhere": {"available": True, "activity_known": True, "needs_input": False, "busy": True},
        }
        with patch("tooling.process_sampler.read_url", side_effect=[
            b'{"service":"aichat","ready":true}', f'window.__SESSION_TOKEN__="{token}"'.encode(),
            json.dumps(status).encode(),
        ]) as request:
            self.assertEqual(activity(8300, {"c1", "c2"}), (token, 1, False))
            request.assert_called_with(8300, "/api/status", {"X-Session-Token": token})
        with patch("tooling.process_sampler.read_url", side_effect=OSError):
            self.assertIsNone(activity(8300, {"c1"}))

    def test_sampler_rejects_other_services_and_non_boolean_readiness(self):
        for response in (b'{"service":"other","ready":true}', b'{"service":"aichat","ready":1}', b'[]'):
            with patch("tooling.process_sampler.read_url", return_value=response) as request:
                self.assertIsNone(activity(8300, {"c1"}))
                request.assert_called_once_with(8300, "/api/ready")

    def test_qualification_pauses_on_status_loss_or_aichat_restart(self):
        active = ("old", 3, False)
        idle = ("old", 0, True)
        self.assertEqual(qualification(active, active, 5, "active"), 5)
        self.assertEqual(qualification(active, ("old", 2, True), 5, "active"), 0)
        self.assertEqual(qualification(active, None, 5, "active"), 0)
        self.assertEqual(qualification(active, ("new", 3, False), 5, "active"), 0)
        self.assertEqual(qualification(("new", 3, False), ("new", 4, True), 5, "active"), 5)
        self.assertEqual(qualification(idle, idle, 5, "idle"), 5)
        self.assertEqual(qualification(idle, ("old", 0, False), 5, "idle"), 0)

    def test_recording_tracks_missing_and_reused_pids_without_raw_commands(self):
        with TemporaryDirectory(dir=TEMP) as directory:
            run = Recording(Path(directory), "live", {})
            run.sample({1: (process(1, 0, "python.exe", "sensitive-argument"), "wrapper")}, "waiting", 0, 0, 1)
            run.sample({1: (process(1, 0, "python.exe", cpu=3), "wrapper")}, "active", 5, 3, 1)
            run.sample({1: (process(1, 0, "python.exe", started=9, cpu=9), "wrapper")}, "active", 5, 3, 1)
            run.finish("partial-termgrid-ended")
            report = json.loads(run.path.read_bytes())
            self.assertEqual(report["state"], "partial-termgrid-ended")
            self.assertEqual(report["intervals"]["active"]["seconds"], 10)
            wrapper = report["intervals"]["active"]["groups"]["wrapper"]
            self.assertEqual(wrapper["cpuSeconds"], 2)
            self.assertEqual(wrapper["cpuObserved"], 0.5)
            self.assertEqual(wrapper["disappeared"], 1)
            with run.path.with_suffix(".csv").open(newline="", encoding="utf-8") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 24)
            self.assertNotIn("sensitive-argument", run.path.read_text(encoding="utf-8"))
            self.assertNotIn("sensitive-argument", run.path.with_suffix(".csv").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
