"""Build a Windows onedir bundle and archive without copying user data."""

import argparse
import hashlib
import importlib.metadata
import importlib.util
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
PORTABLE = Path(__file__).resolve().parent


def write_portable_helpers(bundle):
    shutil.copy2(ROOT / "default-configs.json", bundle / "default-configs.json")
    shutil.copy2(ROOT / "generic.json", bundle / "generic.json")
    shutil.copy2(ROOT / "ai.json", bundle / "ai.json")
    shutil.copy2(ROOT / "restart.bat", bundle / "restart.bat")
    launch_scripts = bundle / "scripts" / "launch"
    launch_scripts.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "scripts" / "launch" / "background-ahk-errors.ahk", launch_scripts)
    select_profile = (
        'set "TERMGRID_LAUNCH_CONFIG=%~dp0generic.json"\n'
        'if /i "%~1"=="--config" if "%~2"=="" exit /b 2\n'
        'if /i "%~1"=="--config" (\n'
        '  set "TERMGRID_LAUNCH_CONFIG=%~f2"\n  shift\n  shift\n'
        ')\n'
    )
    (bundle / "start.bat").write_text(
        '@echo off\nsetlocal\n' + select_profile +
        'if not "%~1"=="" exit /b 2\nstart "" "%~dp0termgrid.exe"\n', encoding="ascii")
    (bundle / "stop.bat").write_text(
        '@echo off\nsetlocal\n' + select_profile +
        'set "force="\nif not "%~1"=="" if /i not "%~1"=="--force" exit /b 2\nif /i "%~1"=="--force" (\n'
        '  set "force=--force"\n  shift\n)\nif not "%~1"=="" exit /b 2\n'
        '"%~dp0termgrid-service.exe" --control stop %force%\nexit /b %errorlevel%\n', encoding="ascii")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python-embed", type=Path, required=True, help="Official python-3.13.13-embed-amd64.zip")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    archive = args.output / f"termgrid-{version}-portable.zip"
    digest = hashlib.sha256(args.python_embed.read_bytes()).hexdigest()
    if digest != "8766a8775746235e23cf5aee5027ab1060bb981d93110577adcf3508aa0cbd55":
        raise ValueError("Embedded Python archive does not match the expected SHA-256")
    if importlib.metadata.version("regex") != "2026.11.15":
        raise ValueError("The build environment must contain regex==2026.11.15")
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
        )
        bundle = build / "dist" / "termgrid"
        bootstrap = bundle / "_bootstrap"
        bootstrap.mkdir()
        with ZipFile(args.python_embed) as source:
            source.extractall(bootstrap)
        shutil.copy2(ROOT / "backend" / "pane_bootstrap.py", bootstrap / "pane_bootstrap.py")
        shutil.copy2(PORTABLE / "wrapper_runner.py", bootstrap / "wrapper_runner.py")
        write_portable_helpers(bundle)
        regex_path = Path(importlib.util.find_spec("regex").origin).parent
        shutil.copytree(regex_path, bootstrap / "regex", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        regex_dist = importlib.metadata.distribution("regex")
        for item in regex_dist.files or []:
            if "license" in str(item).lower() and str(item).startswith("regex-"):
                license_path = Path(regex_dist.locate_file(item))
                if license_path.is_file():
                    shutil.copy2(license_path, bootstrap / "regex-LICENSE.txt")
                    break
        for required in (
            "termgrid.exe",
            "termgrid-service.exe",
            "_bootstrap/python.exe",
            "_bootstrap/LICENSE.txt",
            "_bootstrap/regex-LICENSE.txt",
            "_internal/pyte/__init__.py",
            "_internal/pyte-0.8.2.dist-info/LICENSE",
        ):
            if not (bundle / required).is_file():
                raise RuntimeError(f"Portable bundle is missing {required}")
        with ZipFile(archive, "w", ZIP_DEFLATED) as output:
            output.writestr("termgrid/data/", "")
            for path in sorted(bundle.rglob("*")):
                if path.is_file():
                    output.write(path, Path("termgrid") / path.relative_to(bundle))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    print(archive.resolve())


if __name__ == "__main__":
    main()
