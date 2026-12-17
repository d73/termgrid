"""Check a local release revision against the current checkout using only disposable team data."""

import argparse
import io
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE = """
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from backend.team_store import TeamStore
from backend.team_profiles import profile_files, verify_files

store = TeamStore(Path(sys.argv[1]))
step = sys.argv[2]
if step == 'create':
    store.save({'version': 1, 'agents': {'Ada': {'ai': 'codex'}},
                'teams': {'Alpha': {'members': {'Ada': {'jobTitle': 'Lead'}}}}}, 'new')
snapshot = store.snapshot()
directory = snapshot['directory']
if step == 'upgrade':
    directory['teams']['Alpha']['agreement'] = 'Review together.'
    store.save(directory, snapshot['revision'])
    directory = store.snapshot()['directory']
if step != 'create' and directory['teams']['Alpha']['agreement'] != 'Review together.':
    raise RuntimeError('New agreement was lost')
verify_files(store.root, store.profile_folder('Alpha'), profile_files(directory, 'Alpha'))
"""


def check(revision):
    archive = subprocess.check_output(
        ["git", "archive", "--format=zip", revision, "--", "backend", "config/default.template.jsonc"], cwd=ROOT,
    )
    with tempfile.TemporaryDirectory() as temporary:
        previous = Path(temporary) / "previous"
        app = Path(temporary) / "TermGrid"
        with zipfile.ZipFile(io.BytesIO(archive)) as source:
            source.extractall(previous)
        (app / "config").mkdir(parents=True)
        personal = app / "config/personal.jsonc"
        personal.write_bytes(b"// user file\n{}")
        for code, step in ((previous, "create"), (ROOT, "upgrade"), (previous, "rollback")):
            shutil.copyfile(code / "config/default.template.jsonc", app / "config/default.template.jsonc")
            subprocess.run([sys.executable, "-I", "-B", "-c", PROBE, app, step], cwd=code, check=True, timeout=30)
            if personal.read_bytes() != b"// user file\n{}":
                raise RuntimeError("Personal configuration changed")
            print(step, "passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("revision", help="Trusted local release commit to run")
    check(parser.parse_args().revision)
