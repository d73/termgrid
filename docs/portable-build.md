# Build a portable copy of TermGrid for Windows

The builder produces a ZIP containing the TermGrid executables, Python runtime, three public JSONC files and an empty `logs/` directory. Personal layouts, agent instructions and browser profiles stay on the build machine.

## Prepare the build machine

Use Windows x64 with 64-bit Python 3.13 and the Windows Python launcher (`py`) installed. Open PowerShell in the TermGrid repository root. These commands keep the build tools and output outside the checkout. Change `$build` if you want to keep them somewhere else.

```powershell
$build = Join-Path $env:TEMP 'TermGrid-portable-build'
New-Item -ItemType Directory -Force -Path $build | Out-Null
py -3.13 -m venv (Join-Path $build 'venv')
$python = Join-Path $build 'venv\Scripts\python.exe'
& $python -m pip install --require-hashes --only-binary=:all: -r .\scripts\setup\requirements.lock
& $python -m pip install 'PyInstaller==6.16.0'
```

Download the Windows x64 embeddable Python archive. Keep it zipped. The builder verifies its SHA-256 before packaging it.

```powershell
$embedName = 'python-3.13.13-embed-amd64.zip'
$embed = Join-Path $build $embedName
Invoke-WebRequest "https://www.python.org/ftp/python/3.13.13/$embedName" -OutFile $embed
```

## Build and verify the ZIP

Use a clean Git checkout. The builder checks the frontend inventory against Git, checks the public configuration and program sources for edits, and copies license files from the pinned Python distributions. It rejects unexpected application files, links and private log formats before publishing the ZIP.

The example below produces an unsigned development ZIP. For a signed Windows release, put the Windows SDK SignTool on PATH and append `--certificate <certificate-thumbprint> --timestamp-url <RFC3161-service-url>` to the builder command before the pipe. The certificate must be available to the build account. The builder signs both TermGrid executables and verifies each signature before creating the archive. See [SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool).

```powershell
$out = Join-Path $build 'out'
$zip = & $python .\scripts\portable\build_portable.py --python-embed $embed --output $out |
    Select-Object -Last 1
if ($LASTEXITCODE -ne 0) { throw 'Portable build failed.' }
$expected = ((Get-Content -LiteralPath "$zip.sha256" -Raw) -split '\s+')[0]
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $expected) {
    throw 'The ZIP checksum does not match.'
}
$zip
```

The last line prints the ZIP's full path. The output directory contains `termgrid-<version>-portable.zip` and its `.sha256` companion. Extract the ZIP into a fresh folder and run this check from its `termgrid` subfolder. The loop validates both layouts and reports which layout failed if either exits with an error.

```powershell
foreach ($layout in 'default.jsonc', 'example.config.jsonc') {
    $check = Start-Process -FilePath .\termgrid.exe `
        -ArgumentList '--validate', '--config', ".\config\$layout" `
        -WindowStyle Hidden -Wait -PassThru
    if ($check.ExitCode -ne 0) {
        throw "Validation failed for $layout"
    }
}
```

## Run the portable copy

Copy the ZIP to a Windows x64 PC, extract the entire folder to a writable location and double-click `termgrid\start.bat`. Use `stop.bat` in the same folder to stop the instance. The destination PC needs Chrome for the app window (or a compatible browser selected through `TERMGRID_BROWSER_PATH`). Python is bundled. Install any external programs used by your own pane recipes separately.
