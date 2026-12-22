"""Build a Windows onedir bundle and archive without copying user data."""

import argparse
import hashlib
import importlib.metadata
import re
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


def copy_runtime_notices(bundle):
    lock = (ROOT / "scripts/setup/requirements.lock").read_text(encoding="utf-8")
    packages = re.findall(r"^([\w.-]+)==([\w.+-]+)", lock, re.MULTILINE)
    if not packages:
        raise RuntimeError("Missing pinned runtime dependencies")
    for package, version in packages:
        dist = importlib.metadata.distribution(package)
        if dist.version != version:
            raise RuntimeError(f"Expected {package} {version}, found {dist.version}")
        folder = bundle / "licenses" / f"{package}-{version}"
        folder.mkdir(parents=True)
        for entry in dist.files or ():
            if (entry.parts[0].endswith(".dist-info")
                    and entry.name.upper().startswith(("LICENSE", "NOTICE", "COPYING"))):
                shutil.copyfile(dist.locate_file(entry), folder / entry.name)
        if not any(folder.iterdir()):
            raise RuntimeError(f"No license found for {package}")


def check_contents(bundle, public_static):
    public = {*SHIPPED_CONFIGS, *WINDOWS_CONTROL_FILES, "start.bat", "stop.bat", "termgrid.exe", "termgrid-service.exe"}
    found = set()
    for path in bundle.rglob("*"):
        rel = path.relative_to(bundle).as_posix()
        if path.is_symlink() or path.is_junction():
            raise RuntimeError(f"Unexpected link in portable bundle: {rel}")
        if not path.is_file():
            continue
        found.add(rel)
        if rel.startswith("_internal/static/"):
            if rel.removeprefix("_internal/") not in public_static:
                raise RuntimeError(f"Untracked static asset: {rel}")
        elif rel not in public and not rel.startswith(("_internal/", "_bootstrap/", "licenses/", "desktop/bin/Release/net8.0-windows/")):
            raise RuntimeError(f"Unexpected portable file: {rel}")
        if path.suffix.lower() in {".log", ".jsonl", ".pem", ".key", ".env", ".lock"} or path.name == ".env":
            raise RuntimeError(f"Private file in portable bundle: {rel}")
    missing = {f"_internal/{name}" for name in public_static} - found
    if missing:
        raise RuntimeError(f"Missing frontend files: {sorted(missing)}")


def sign_programs(bundle, certificate, timestamp_url):
    for program in ("termgrid.exe", "termgrid-service.exe"):
        path = bundle / program
        subprocess.run(["signtool", "sign", "/sha1", certificate, "/fd", "SHA256", "/tr", timestamp_url,
                        "/td", "SHA256", path], check=True)
        subprocess.run(["signtool", "verify", "/pa", path], check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python-embed", type=Path, required=True, help="Official python-3.13.13-embed-amd64.zip")
    parser.add_argument("--certificate", help="Windows signing certificate thumbprint")
    parser.add_argument("--timestamp-url", help="RFC 3161 timestamp service")
    args = parser.parse_args()
    if bool(args.certificate) != bool(args.timestamp_url):
        parser.error("Supply both --certificate and --timestamp-url to sign a release")
    subprocess.run(["git", "diff", "--exit-code", "--quiet", "HEAD", "--", "static", *SHIPPED_CONFIGS,
                    *WINDOWS_CONTROL_FILES, "backend", "scripts/portable"], cwd=ROOT, check=True)
    public_static = set(subprocess.check_output(
        ["git", "ls-files", "-z", "--", "static"], cwd=ROOT, text=True, encoding="utf-8",
    ).strip("\0").split("\0"))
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
        host = bundle / "desktop/bin/Release/net8.0-windows"
        subprocess.run(["dotnet", "publish", str(ROOT / "desktop"), "-c", "Release",
                        "--self-contained", "true", "-r", "win-x64", "-o", str(host)], check=True)
        bootstrap = bundle / "_bootstrap"
        bootstrap.mkdir()
        with ZipFile(args.python_embed) as source:
            source.extractall(bootstrap)
        shutil.copy2(ROOT / "backend" / "pane_bootstrap.py", bootstrap / "pane_bootstrap.py")
        write_portable_helpers(bundle)
        copy_runtime_notices(bundle)
        (bundle / "_internal" / "termgrid-version.txt").write_text(f"{version}\n", encoding="utf-8")
        for required in (
            "termgrid.exe",
            "termgrid-service.exe",
            "desktop/bin/Release/net8.0-windows/TermGrid.exe",
            "_bootstrap/python.exe",
            "_bootstrap/LICENSE.txt",
            "_internal/THIRD_PARTY.md",
            "_internal/static/assets/fonts/OFL.txt",
            *SHIPPED_CONFIGS,
            *WINDOWS_CONTROL_FILES,
            "_internal/pyte/__init__.py",
            "_internal/pyte-0.8.2.dist-info/LICENSE",
        ):
            if not (bundle / required).is_file():
                raise RuntimeError(f"Portable bundle is missing {required}")
        check_contents(bundle, public_static)
        if args.certificate:
            sign_programs(bundle, args.certificate, args.timestamp_url)
        with ZipFile(build / archive.name, "w", ZIP_DEFLATED) as output:
            output.writestr("termgrid/logs/", "")
            node_module_marker = bundle / "_internal" / "static" / "package.json"
            for path in sorted(bundle.rglob("*")):
                if path.is_file() and path != node_module_marker:
                    output.write(path, Path("termgrid") / path.relative_to(bundle))
        (build / archive.name).replace(archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    print(archive.resolve())


if __name__ == "__main__":
    main()
