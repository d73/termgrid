# Windows quality checks

Run from the repository root with a dedicated, activated Python 3.12 or 3.13 x64 test environment, Node 24 and npm. Keep test dependencies separate from the app-managed environment.

```powershell
python -m pip install --only-binary=:all: --require-hashes -r scripts/setup/requirements.lock
python -m pip install httpx2==2.18.1 ruff==0.17.5
npm ci --prefix tooling/checks --ignore-scripts
python tooling/checks/check.py
```

The command runs Ruff, Pyright on the modules listed in pyrightconfig.json, ESLint on first-party browser code, Node tests and Python discovery. Use `--static-only` for a quick check. Add `--report` to see the remaining style rules and all backend type diagnostics. These additional reports are advisory. Review the skipped test count separately.

The Windows workflow runs on pushes and pull requests. It also tests fresh setup on an isolated desktop, Windows terminal integration, browser draft recovery, the 100-switch soak and dependency advisories. The vendor audit lock records the xterm versions in THIRD_PARTY.md. Update it whenever those assets change.

## Release checks

- Run `python tooling/checks/upgrade.py <trusted-local-commit>` with a trusted release revision. It runs that revision's backend on a disposable directory, edits the team with today's code and reopens it with the older code. This covers team data compatibility. Test deployed executables separately.
- Run `python -m tests.soak --hours 8` for a longer endurance check. It alternates two disposable teams with 32 members each, uses real activation locks, instruction publication and authenticated loopback bridge clients, and launches no AI providers. After 100 rapid switches it runs roughly once per minute. The test fails on stale owners, sockets left open or growth above eight handles, zero extra Python threads or two million traced bytes after warmup. These budgets are regression indicators. Browser GPU memory and provider processes need separate observation.
- Run the [portable build checks](portable-build.md) on a clean release machine. Test the signed archive on a clean Windows VM and verify upgrades against a backup before publishing.
- Review runtime and artwork notices in [THIRD_PARTY.md](THIRD_PARTY.md). Dependency advisories and the license inventory do not establish redistribution rights for artwork or native components.

## Support

Run `python -m backend.support` locally to print build and Python versions, aggregate browser event counts and a skipped-record count. The report reads bounded diagnostics files directly under profile log folders. It excludes profile names, paths, terminal contents and raw log records. Review the output before sharing. Startup error messages redact common credentials but may contain personal details from application or provider output.
