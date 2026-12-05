"""Build a Windows onedir bundle and archive without copying user data."""

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
PORTABLE = Path(__file__).resolve().parent
SHIPPED_CONFIGS = (
    "config/default.jsonc",
    "config/default.template.jsonc",
    "config/example.config.jsonc",
)
WINDOWS_CONTROL_FILES = ("restart.bat", "scripts/setup/control.bat", "scripts/setup/interactive-console.ps1")


def write_portable_helpers(bundle):
    for filename in (*SHIPPED_CONFIGS, *WINDOWS_CONTROL_FILES):
        destination = bundle / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / filename, destination)
    select_profile = (
        'set "TERMGRID_CONFIG_CALLER_DIR=%CD%"\n'
        'set "TERMGRID_LAUNCH_CONFIG="\n'
        'if /i "%~1"=="--config" if "%~2"=="" exit /b 2\n'
        'if /i "%~1"=="--config" (\n'
        '  set "TERMGRID_LAUNCH_CONFIG=%~2"\n  shift\n  shift\n'
        ')\n'
    )
    (bundle / "start.bat").write_text(
        '@echo off\nsetlocal DisableDelayedExpansion\n' + select_profile +
        'if not "%~1"=="" exit /b 2\n'
        '"%~dp0termgrid-service.exe" --validate\n'
        'if errorlevel 1 exit /b 1\n'
        'start "" "%~dp0termgrid.exe"\nexit /b %errorlevel%\n', encoding="ascii")
    (bundle / "stop.bat").write_text(
        '@echo off\nsetlocal DisableDelayedExpansion\n'
        '"%~dp0scripts\\setup\\control.bat" portable-stop %*\n', encoding="ascii")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python-embed", type=Path, required=True, help="Official python-3.13.13-embed-amd64.zip")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with (ROOT / "tooling" / "python" / "pyproject.toml").open("rb") as manifest:
        version = tomllib.load(manifest)["project"]["version"]
    archive = args.output / f"termgrid-{version}-portable.zip"
    digest = hashlib.sha256(args.python_embed.read_bytes()).hexdigest()
    if digest != "8766a8775746235e23cf5aee5027ab1060bb981d93110577adcf3508aa0cbd55":
        raise ValueError("Embedded Python archive does not match the expected SHA-256")
    with tempfile.TemporaryDirectory(prefix="termgrid-build-", dir=args.output) as temporary:
        build = Path(temporary)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "PyInstaller",
                "--noconfirm",
                "--distpath",
                str(build / "dist"),
                "--workpath",
                str(build / "work"),
                str(PORTABLE / "termgrid.spec"),
            ],
            cwd=ROOT,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        bundle = build / "dist" / "termgrid"
        bootstrap = bundle / "_bootstrap"
        bootstrap.mkdir()
        with ZipFile(args.python_embed) as source:
            source.extractall(bootstrap)
        shutil.copy2(ROOT / "backend" / "pane_bootstrap.py", bootstrap / "pane_bootstrap.py")
        write_portable_helpers(bundle)
        (bundle / "_internal" / "termgrid-version.txt").write_text(f"{version}\n", encoding="utf-8")
        for required in (
            "termgrid.exe",
            "termgrid-service.exe",
            "_bootstrap/python.exe",
            "_bootstrap/LICENSE.txt",
            *SHIPPED_CONFIGS,
            *WINDOWS_CONTROL_FILES,
            "_internal/pyte/__init__.py",
            "_internal/pyte-0.8.2.dist-info/LICENSE",
        ):
            if not (bundle / required).is_file():
                raise RuntimeError(f"Portable bundle is missing {required}")
        with ZipFile(archive, "w", ZIP_DEFLATED) as output:
            output.writestr("termgrid/data/", "")
            node_module_marker = bundle / "_internal" / "static" / "package.json"
            for path in sorted(bundle.rglob("*")):
                if path.is_file() and path != node_module_marker:
                    output.write(path, Path("termgrid") / path.relative_to(bundle))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    print(archive.resolve())


if __name__ == "__main__":
    main()
