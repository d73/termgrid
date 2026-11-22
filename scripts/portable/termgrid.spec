# Reproducible onedir layout: pyte remains loose source, not embedded in PYZ.
from PyInstaller.utils.hooks import collect_data_files, copy_metadata
from pathlib import Path

portable = Path(SPECPATH)
root = portable.parent.parent

analysis = Analysis(
    [str(portable / 'portable_entry.py'), str(portable / 'portable_service.py')],
    pathex=[str(root)],
    datas=[(str(root / 'static'), 'static'), (str(root / 'docs' / 'THIRD_PARTY.md'), '.')]
        + copy_metadata('pyte') + copy_metadata('wcwidth') + collect_data_files('winpty', includes=['*.exe']),
    hiddenimports=['uvicorn.logging', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto',
                   'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan.on', 'winpty', 'pyte'],
    module_collection_mode={'pyte': 'py'},
)
pyz = PYZ(analysis.pure)
launcher = EXE(pyz, analysis.scripts[:-2] + [analysis.scripts[-2]], [], exclude_binaries=True, name='termgrid', console=False)
service = EXE(pyz, analysis.scripts[:-2] + [analysis.scripts[-1]], [], exclude_binaries=True, name='termgrid-service', console=True)
coll = COLLECT(launcher, service, analysis.binaries, analysis.datas, name='termgrid')
