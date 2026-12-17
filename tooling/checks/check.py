"""Run from the checkout with the test interpreter after npm ci --prefix tooling/checks."""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "tooling/checks/node_modules/.bin"


def run(*args, required=True):
    print("+", *args, flush=True)
    return subprocess.run(args, cwd=ROOT).returncode == 0 or not required


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--static-only", action="store_true")
    parser.add_argument("--report", action="store_true", help="Also display outstanding style findings")
    args = parser.parse_args()
    lint = ["ruff", "check", "--config", "tooling/python/pyproject.toml", "backend", "tests",
            "scripts/setup/setup-termgrid.pyw", "scripts/portable/build_portable.py", "tooling/checks"]
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    types = [BIN / "pyright.cmd", "--project", "tooling/python/pyrightconfig.json", "--pythonpath", sys.executable, "--pythonversion", version]
    if args.report:
        run(*lint, "--statistics", required=False)
    results = [
        run(*lint, "--extend-ignore", "E402,E501,E701,E702,SIM105,SIM112,SIM117"),
        run(*types),
        run(BIN / "eslint.cmd", "-c", "tooling/checks/eslint.config.mjs", "static"),
    ]
    if not args.static_only:
        results.append(run("node", "--test", *sorted(ROOT.glob("tests/*.test.js"))))
        results.append(run(sys.executable, "-m", "unittest", "discover", "-s", "tests"))
    return int(not all(results))


if __name__ == "__main__":
    sys.exit(main())
