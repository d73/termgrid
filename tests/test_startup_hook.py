"""Test profile startup with real hidden hooks and no browser or terminal children."""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from backend import app_factory, control, jsonc, launch_entry, service, startup_hook
from backend.app_factory import lifespan
from backend.instance import START_TIMEOUT
from backend.jsonc import Document
from backend.layout_config import load_layout, rebuild_layout, serialize_layout
from backend.paths import personal_default_layout, shipped_default_layout
from tests._test_paths import TEMP
from tests.layout_fixture import RetryTemporaryDirectory, isolated_app, write_layout
from tests.test_profile_isolation import free_port


class StartupHookTests(unittest.TestCase):
    def setUp(self):
        self.parent = Path(self.enterContext(RetryTemporaryDirectory(prefix="profile fixture ", dir=TEMP)))
        self.root = isolated_app(self.parent)
        self.cwd = self.parent / "Temp" / "starter"
        self.scratch = self.parent / "Temp" / "Scratch" / "starter"
        self.layout = write_layout(
            self.parent, [{"workspace": "Test", "panes": ["starter"]}],
            recipes={"starter": {"executable": sys.executable, "paneWorkspace": True,
                                 "cwd": str(self.cwd), "autoStart": True}},
        )
        self.script = self.root / "fixture command.py"
        self.command = [sys.executable, self.script.name, "one argument & literal"]
        self.transitions = self.root / "transitions.txt"
        self.enterContext(patch.dict(os.environ, {"TERMGRID_INSTANCE_CONFIG": str(self.layout)}))
        self.enterContext(patch.object(launch_entry, "app_root", return_value=self.root))
        self.enterContext(patch.object(control, "app_root", return_value=self.root))
        self.enterContext(patch.multiple(service, INSTALL_ROOT=self.root, STATIC_ROOT=self.root / "static"))

    def configure(self, source, command=None):
        self.script.write_text(source, encoding="utf-8")
        layout = Document(self.layout).root.value
        layout["startup_cmd"] = self.command if command is None else command
        self.layout.write_text(json.dumps(layout), encoding="utf-8")

    def test_launch_recreates_missing_pane_and_scratch_without_a_hook(self):
        with (patch("uvicorn.Server") as server, patch.object(service, "claim_port") as port):
            port.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 8792)
            service.main()
            self.assertTrue(self.cwd.is_dir())
            self.assertTrue(self.scratch.is_dir())
            self.cwd.rmdir()
            self.scratch.rmdir()
            service.main()
            self.assertTrue(self.cwd.is_dir())
            self.assertTrue(self.scratch.is_dir())
            self.assertEqual(2, server.return_value.run.call_count)

    def test_hook_provisions_workspace_before_one_automatic_start(self):
        self.configure(
            "import os, sys\n"
            "from pathlib import Path\n"
            f"assert Path.cwd() == Path({str(self.root)!r})\n"
            f"assert Path(os.environ['TERMGRID_INSTANCE_CONFIG']) == Path({str(self.layout)!r})\n"
            "assert sys.argv[1:] == ['one argument & literal']\n"
            f"Path({str(self.cwd)!r}).mkdir(parents=True)\n"
            f"Path({str(self.scratch)!r}).mkdir(parents=True)\n"
            "with Path('transitions.txt').open('a') as trace:\n"
            "    trace.write('hook\\n')\n"
        )

        async def automatic(panes):
            self.assertEqual(1, len(panes))
            self.assertEqual(self.cwd, Path(panes[0].definition["cwd"]))
            self.assertTrue(self.scratch.is_dir())
            with self.transitions.open("a", encoding="utf-8") as trace:
                trace.write("pane\n")

        async def serve(app):
            async with lifespan(app):
                await asyncio.sleep(0)

        with (patch("uvicorn.Server") as server,
              patch.object(service, "claim_port") as port,
              patch.object(app_factory, "start_automatic", side_effect=automatic)):
            server.return_value.run.side_effect = lambda **_: asyncio.run(serve(server.call_args.args[0].app))
            port.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 8792)
            service.main()

        self.assertEqual(["hook", "pane"], self.transitions.read_text(encoding="utf-8").splitlines())

    def test_validation_preparation_and_control_preflight_do_not_execute(self):
        self.configure("raise AssertionError('validation ran the hook')\n")
        self.assertEqual(0, launch_entry.main(["--config", str(self.layout), "--validate"]))
        with patch.object(control, "start") as start:
            self.assertEqual(0, control.main(["start", "--config", str(self.layout)]))
            self.assertEqual(START_TIMEOUT + startup_hook.HOOK_TIMEOUT, start.call_args.args[0].startup_timeout)
        self.assertFalse(self.cwd.exists())
        self.assertFalse(self.scratch.exists())
        self.assertEqual(0, launch_entry.main(["--config", str(self.layout), "--prepare-workspaces"]))
        self.assertTrue(self.cwd.is_dir())
        self.assertTrue(self.scratch.is_dir())

    def test_expanded_hook_keeps_argument_boundaries_and_rejects_pane_scope(self):
        self.enterContext(patch.dict(os.environ, {
            "TG_TEST_HOOK_PY": sys.executable,
            "TG_TEST_HOOK_ARG": "one argument & literal",
        }))
        receipt = self.root / "hook-argv.json"
        self.configure(
            "import json, sys\n"
            "from pathlib import Path\n"
            f"Path({str(receipt)!r}).write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n",
            ["${TG_TEST_HOOK_PY}", "${APP}/fixture command.py", "${TG_TEST_HOOK_ARG}", "$${name}"],
        )
        source = self.layout.read_bytes()
        self.assertEqual(0, launch_entry.main(["--config", str(self.layout), "--validate"]))
        self.assertFalse(receipt.exists())
        layout = load_layout(self.layout, root=self.root)
        layout.data_dir.mkdir(parents=True, exist_ok=True)
        startup_hook.run_startup_hook(layout, self.root)
        self.assertEqual(["one argument & literal", "${name}"], json.loads(receipt.read_bytes()))
        self.assertEqual(source, self.layout.read_bytes())

        invalid = layout.raw | {"startup_cmd": ["${name}"]}
        self.layout.write_text(json.dumps(invalid), encoding="utf-8")
        with redirect_stderr(StringIO()) as errors:
            self.assertEqual(1, launch_entry.main(["--config", str(self.layout), "--validate"]))
        self.assertIn("startup_cmd.0", errors.getvalue())

    @unittest.skipUnless(os.name == "nt", "the cutover fixture includes a Windows batch file")
    def test_aichat_cutover_keeps_comments_and_requires_an_exe_hook(self):
        fixture_path = os.environ.get("TERMGRID_AICHAT_MIGRATION_FIXTURE")
        if not fixture_path:
            self.skipTest("Set TERMGRID_AICHAT_MIGRATION_FIXTURE to the pinned Job #260 fixture")
        fixture_bytes = Path(fixture_path).read_bytes()
        self.assertEqual(
            "cc7bc5e48a1ca9470cacf3da72cbed28eada571dbfe0531eb869e200e1e52689",
            hashlib.sha256(fixture_bytes).hexdigest(),
        )
        files = json.loads(fixture_bytes)["before"]["files"]
        original = files["TermGrid/config/layout.jsonc"]
        sample = self.root / "config" / "migration-sample.jsonc"
        sample.write_bytes(original.encode("utf-8"))
        document = Document(sample)
        migrated_command = ["../aiChat/windows/start.bat"]
        updated = dict(document.root.value, startup_cmd=migrated_command)
        migrated = jsonc.patch(document, updated, array_identity=lambda index, _: index)
        sample.write_bytes(migrated.encode("utf-8"))

        self.assertEqual(original.replace(document.root.value["startup_cmd"][0], migrated_command[0], 1), Document(sample).source)
        self.assertEqual(updated, Document(sample).root.value)

        windows = self.parent / "aiChat" / "windows"
        windows.mkdir(parents=True)
        batch = windows / "start.bat"
        batch.write_text("@exit /b 99\n", encoding="utf-8")
        self.assertEqual(batch.resolve(), (self.root / migrated_command[0]).resolve())
        self.configure("raise AssertionError('batch hook ran')", command=migrated_command)
        layout = load_layout(self.layout, root=self.root)
        with self.assertRaisesRegex(RuntimeError, r"requires a local \.exe on Windows"):
            startup_hook.run_startup_hook(layout, self.root)

        script = windows / "sync.py"
        receipt = self.root / "hook-ran"
        script.write_text(
            f"from pathlib import Path\nPath({str(receipt)!r}).touch()\n", encoding="utf-8"
        )
        self.configure("raise AssertionError('wrong script ran')", command=[sys.executable, "../aiChat/windows/sync.py"])
        layout = load_layout(self.layout, root=self.root)
        layout.data_dir.mkdir(parents=True, exist_ok=True)
        startup_hook.run_startup_hook(layout, self.root)
        self.assertTrue(receipt.is_file())

    def test_failure_timeout_and_unprovisioned_workspace_stop_before_service(self):
        cases = (
            ("import sys; print('sync diagnostic', file=sys.stderr); sys.exit(7)", 10,
             r"(?s)startup_cmd exited with code 7.*sync diagnostic", "failed"),
            ("import time; time.sleep(20)", 0.5, "startup_cmd timed out after 0.5 seconds", "timeout"),
            ("pass", 10, "working directory does not exist", "failed"),
        )
        for source, timeout, diagnostic, outcome in cases:
            with (self.subTest(source=source),
                  patch.object(startup_hook, "HOOK_TIMEOUT", timeout),
                  patch.object(service, "claim_port") as claim,
                  patch.object(control, "ServiceStartupEvents") as events,
                  patch.object(app_factory, "start_automatic") as panes):
                self.configure(source)
                with self.assertRaisesRegex((RuntimeError, ValueError), diagnostic):
                    service.main()
                claim.assert_not_called()
                panes.assert_not_called()
                report = events.return_value.report
                self.assertEqual([call.args for call in report.call_args_list],
                                 [("sync", "started"), ("sync", outcome)])

    def test_serialization_and_runtime_rebuild_require_managed_workspace(self):
        self.configure("raise AssertionError('layout edit ran the hook')\n")
        preflight = load_layout(self.layout, root=self.root)
        updated = preflight.raw | {"settings": {"fontSize": 16}}
        for edit in (serialize_layout, rebuild_layout):
            with self.subTest(edit=edit.__name__):
                with self.assertRaisesRegex(ValueError, "working directory does not exist"):
                    edit(preflight, updated)
        self.assertFalse(self.cwd.exists())
        self.assertFalse(self.scratch.exists())

    @unittest.skipUnless(os.name == "nt", "the managed launcher uses pythonw.exe")
    def test_control_start_reuse_and_restart_run_once_per_new_instance(self):
        self.layout = write_layout(self.parent, [{"workspace": "Test", "panes": []}],
                                   port=free_port(), keep_running=True)
        self.configure("with open('transitions.txt', 'a') as trace: trace.write('hook\\n')\n")

        def invoke(action, *options):
            return subprocess.run(
                [sys.executable, "-B", "-m", "backend.control", action,
                 "--config", str(self.layout), *options],
                cwd=self.root, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"},
                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=55,
            )

        try:
            for action, expected_runs in (("start", 1), ("start", 1), ("restart", 2)):
                result = invoke(action)
                self.assertEqual(0, result.returncode, f"{result.stdout}\n{result.stderr}")
                self.assertEqual(["hook"] * expected_runs,
                                 self.transitions.read_text(encoding="utf-8").splitlines())
        finally:
            result = invoke("stop", "--force")
            self.assertEqual(0, result.returncode, f"{result.stdout}\n{result.stderr}")

    @unittest.skipUnless(os.name == "nt", "the managed launcher uses pythonw.exe")
    def test_control_reuses_shipped_default_then_restarts_into_personal_copy(self):
        shipped = shipped_default_layout(self.root)
        personal = personal_default_layout(self.root)
        shipped.parent.mkdir(parents=True, exist_ok=True)
        self.layout = shipped
        self.layout.write_text(json.dumps({
            "profile": "default", "port": free_port(), "keep_running_without_browser": True,
            "workspaces": [{"workspace": "Test", "panes": []}],
        }), encoding="utf-8")
        self.configure(
            "import os\n"
            "from pathlib import Path\n"
            "with open('transitions.txt', 'a', encoding='utf-8') as trace:\n"
            "    trace.write(Path(os.environ['TERMGRID_INSTANCE_CONFIG']).name + '\\n')\n"
        )
        env = os.environ.copy()
        for key in ("TERMGRID_INSTANCE_CONFIG", "TERMGRID_LAUNCH_CONFIG", "TERMGRID_PROFILE"):
            env.pop(key, None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        def invoke(action, *options):
            result = subprocess.run(
                [sys.executable, "-B", "-m", "backend.control", action, *options],
                cwd=self.root, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=55,
            )
            self.assertEqual(0, result.returncode, f"{result.stdout}\n{result.stderr}")
            return result.stdout

        self.assertFalse((self.root / "data").exists())
        try:
            invoke("start")
            personal.parent.mkdir(exist_ok=True)
            personal.write_bytes(shipped.read_bytes())
            invoke("start")
            self.assertIn(str(shipped), invoke("status"))
            self.assertEqual([shipped.name], self.transitions.read_text(encoding="utf-8").splitlines())
            invoke("restart")
            self.assertIn(str(personal), invoke("status"))
            self.assertEqual([shipped.name, personal.name],
                             self.transitions.read_text(encoding="utf-8").splitlines())
        finally:
            invoke("stop", "--force")

    @unittest.skipUnless(os.name == "nt", "the hook process tree is contained by a Windows Job Object")
    def test_timeout_stops_descendants(self):
        started = self.root / "descendant-started"
        late = self.root / "descendant-finished"
        child = ("import time; from pathlib import Path; "
                 f"Path({str(started)!r}).touch(); "
                 f"time.sleep(3); Path({str(late)!r}).touch()")
        self.configure(
            "import subprocess, sys, time\n"
            f"subprocess.Popen([sys.executable, '-c', {child!r}], creationflags=subprocess.CREATE_NO_WINDOW)\n"
            "time.sleep(10)\n"
        )
        with patch.object(startup_hook, "HOOK_TIMEOUT", 2):
            with self.assertRaisesRegex(RuntimeError, "startup_cmd timed out"):
                service.main()
        self.assertTrue(started.is_file(), "the descendant must start before the timeout")
        time.sleep(2)
        self.assertFalse(late.exists(), "a timed-out descendant must not continue running")

    def test_requires_argv_and_refuses_recursive_launch(self):
        for invalid in ('"a shell command"', '[]', '[42]', '[""]'):
            with self.subTest(argv=invalid):
                self.configure("pass", command=json.loads(invalid))
                with self.assertRaisesRegex(ValueError, "expected|startup_cmd"):
                    load_layout(self.layout, root=self.root)
        self.configure("pass")
        with patch.dict(os.environ, {startup_hook.HOOK_ACTIVE: "1"}), redirect_stderr(StringIO()):
            with self.assertRaisesRegex(RuntimeError, "inside a startup hook"):
                service.main()
            self.assertEqual(1, control.main(["restart", "--config", str(self.layout)]))
            self.assertEqual(0, launch_entry.main(["--validate"]))
